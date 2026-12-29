import logging
import re
import threading
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, Signal

from ..ai import AI
from ..db import Database
from ..llm import Correction, describe_error
from .anki_connect import AnkiConnectError, Result, send
from .export import write_apkg, write_csv
from .store import CardStore

log = logging.getLogger(__name__)

CHUNK = 1200  # caracteres por pedido: textos longos são corrigidos por partes


def _chunks(text: str) -> list[str]:
    """Divide em blocos de linhas inteiras."""
    parts: list[str] = []
    for line in text.splitlines():
        if parts and len(parts[-1]) + len(line) < CHUNK:
            parts[-1] += f"\n{line}"
        else:
            parts.append(line)
    return parts


class CardsController(QObject):
    """Cartões: pedidos à IA para montá-los e exportação, fora da thread principal."""

    changed = Signal()  # cartões ou baralhos
    answered = Signal(int, object, str)  # pedido, resultado, erro
    export_status = Signal(str)
    exported = Signal(str, object)  # mensagem, arquivo gerado ou None

    _exported = Signal(str, object, object)
    _done = Signal(int, object, str)

    def __init__(self, ai: AI, db: Database, settings: QSettings):
        super().__init__()
        self._ai, self._settings = ai, settings
        self.store = CardStore(db)
        self.exporting = False
        self._last = 0
        self._queue: deque[tuple[int, str, str, str]] = deque()
        self._running: int | None = None
        queued = Qt.ConnectionType.QueuedConnection
        self._done.connect(self._on_done, queued)
        self._exported.connect(self._on_exported, queued)
        ai.prepared.connect(lambda _: self._pump())

    # ---------- IA ----------

    def correct(self, text: str, language: str) -> int:
        """Pede a versão corrigida de uma fala. O resultado chega por `answered`."""
        return self._ask("correct", text, language)

    def explain(self, text: str, language: str) -> int:
        """Pede o verso de um cartão."""
        return self._ask("explain", text, language)

    def cancel(self) -> int | None:
        """Descarta os pedidos que ainda não começaram e devolve o que está em andamento."""
        self._queue.clear()
        self._ai.reserve("cards", self._running is not None)
        return self._running

    # ---------- preferências ----------

    def preferred_deck(self, language: str) -> str:
        """Último baralho usado para o idioma; no primeiro cartão, o nome do idioma."""
        name = self._settings.value(f"deck_{language}", "", str)
        if name and any(deck["name"].casefold() == name.casefold() for deck in self.store.decks()):
            return name
        return f"{language[:1].upper()}{language[1:]}" or "Padrão"

    def remember_deck(self, language: str, name: str) -> None:
        self._settings.setValue(f"deck_{language}", name)

    @property
    def speech_content(self) -> int:
        """Última escolha de conteúdo para os cartões de uma conversa."""
        return self._settings.value("speech_cards", 2, int)

    @speech_content.setter
    def speech_content(self, value: int) -> None:
        self._settings.setValue("speech_cards", value)

    def _ask(self, kind: str, text: str, language: str) -> int:
        self._last += 1
        self._queue.append((self._last, kind, text, language or "línguas estrangeiras"))
        if self._ai.error:
            self._ai.prepare()
        self._pump()
        return self._last

    def _pump(self) -> None:
        self._ai.reserve("cards", self._running is not None or bool(self._queue))
        if self._running is not None or not self._queue or self._ai.preparing:
            return
        request, kind, text, language = self._queue.popleft()
        self._running = request
        if not self._ai.ready:
            self._done.emit(request, None, self._ai.error or "A IA ainda não está pronta.")
            return
        llm = self._ai.llm

        def work():
            try:
                if kind == "explain":
                    result = llm.explain(text, language)
                else:
                    parts = [llm.correct(part, language) for part in _chunks(text)]
                    result = Correction(
                        corrected="\n".join(p.corrected.strip() for p in parts),
                        explanation="\n".join(p.explanation.strip() for p in parts),
                        translation="\n".join(p.translation.strip() for p in parts),
                    )
                self._done.emit(request, result, "")
            except Exception as exc:
                log.warning("Cartões: %s", exc)
                self._done.emit(request, None, describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_done(self, request: int, result, error: str) -> None:
        self._running = None
        self.answered.emit(request, result, error)
        self._pump()

    # ---------- exportação ----------

    def export(self, target: str, deck_id: int | None) -> None:
        """target: "apkg", "csv" ou "anki". Sem baralho, exporta todos."""
        if self.exporting:
            return
        rows = self.store.export_rows(deck_id)
        if not rows["notes"]:
            self.exported.emit("Não há cartões para exportar.", None)
            return
        self.exporting = True
        name = self.store.deck(deck_id)["name"] if deck_id is not None else "Todos os baralhos"
        self.export_status.emit("Exportando…")

        def work():
            try:
                if target == "anki":
                    result = send(rows, self.export_status.emit)
                    self._exported.emit(_describe(result), None, result.links)
                    return
                path = _destination(name, target)
                (write_apkg if target == "apkg" else write_csv)(rows, path)
                self._exported.emit(f"Salvo em Downloads: {path.name}", path, None)
            except AnkiConnectError as exc:
                self._exported.emit(str(exc), None, None)
            except OSError as exc:
                self._exported.emit(f"Não foi possível salvar o arquivo: {exc.strerror}.", None, None)
            except Exception:
                log.exception("Falha ao exportar")
                self._exported.emit("Falha ao exportar. Os detalhes estão no log.", None, None)

        threading.Thread(target=work, daemon=True).start()

    def _on_exported(self, message: str, path: Path | None, links: dict | None) -> None:
        self.exporting = False
        if links:
            self.store.link_to_anki(links)
        self.exported.emit(message, path)


def _destination(name: str, suffix: str) -> Path:
    """Arquivo em Downloads, sem substituir um que já exista."""
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
    folder.mkdir(parents=True, exist_ok=True)
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " - ", name).strip(" .-")[:80] or "Baralho"
    path = folder / f"{base}.{suffix}"
    number = 2
    while path.exists():
        path = folder / f"{base} ({number}).{suffix}"
        number += 1
    return path


def _describe(result: Result) -> str:
    def count(n: int, one: str, many: str) -> str:
        return f"{n} {one if n == 1 else many}"

    parts = [count(result.added, "nota nova", "notas novas")]
    if result.updated:
        parts.append(count(result.updated, "atualizada", "atualizadas"))
    if result.unchanged:
        parts.append(count(result.unchanged, "já estava lá", "já estavam lá"))
    return f"Enviado ao Anki: {', '.join(parts)}."
