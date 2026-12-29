import logging
import re
import sqlite3
import tempfile
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, Signal

from ..ai import AI
from ..db import Database
from ..llm import Correction, describe_error
from . import media
from .anki_connect import AnkiConnectError, Result, deck_names, fetch, send
from .export import write_apkg, write_csv
from .importer import Cancelled, ImportOptions, connect, count_known, run
from .package import ImportFailed, Package, read_package
from .player import Player
from .store import CardStore
from .textfile import read_text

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

    import_progress = Signal(str, int, int)  # etapa, feito, total
    import_ready = Signal(str, object, str)  # tarefa, resultado, erro

    _exported = Signal(str, object, object)
    _import_done = Signal(int, str, object, str)
    _done = Signal(int, object, str)

    def __init__(self, ai: AI, db: Database, settings: QSettings):
        super().__init__()
        self._ai, self._settings = ai, settings
        self._path = db.path
        self.store = CardStore(db.connection)
        self.player = Player()
        self.exporting = False
        self.importing = False
        self._import = 0  # número da tarefa atual; as anteriores foram canceladas
        self._folder: tempfile.TemporaryDirectory | None = None
        self._media_lock = threading.Lock()  # importar e limpar a pasta de mídia não se misturam
        self._last = 0
        self._queue: deque[tuple[int, str, str, str]] = deque()
        self._running: int | None = None
        queued = Qt.ConnectionType.QueuedConnection
        self._done.connect(self._on_done, queued)
        self._exported.connect(self._on_exported, queued)
        self._import_done.connect(self._on_import_done, queued)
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

    @property
    def autoplay(self) -> bool:
        """Tocar os áudios assim que cada lado do cartão aparece."""
        return self._settings.value("card_autoplay", True, bool)

    @autoplay.setter
    def autoplay(self, value: bool) -> None:
        self._settings.setValue("card_autoplay", value)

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
        self.exporting = True
        name = self.store.deck(deck_id)["name"] if deck_id is not None else "Todos os baralhos"
        self.export_status.emit("Exportando…")

        def work():
            try:
                rows = self._read_for_export(deck_id)
                if not rows["notes"]:
                    self._exported.emit("Não há cartões para exportar.", None, None)
                    return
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

    def _read_for_export(self, deck_id: int | None) -> dict:
        """Leitura por outra conexão, para não prender a janela em baralhos grandes."""
        connection = connect(self._path)
        connection.row_factory = sqlite3.Row
        try:
            return CardStore(connection).export_rows(deck_id)
        finally:
            connection.close()

    def _on_exported(self, message: str, path: Path | None, links: dict | None) -> None:
        self.exporting = False
        if links:
            self.store.link_to_anki(links)
        self.exported.emit(message, path)


    # ---------- importação ----------

    def open_file(self, path: Path) -> None:
        """Lê um arquivo para mostrar o resumo: Package ou TextFile, com quantas notas já existem."""

        def work(check: Callable[[], None]):
            self.import_progress.emit("Lendo o arquivo…", 0, 0)
            if path.suffix.lower() in (".apkg", ".colpkg"):
                package = read_package(path, self._workdir, check)
                return package, count_known(package, self._path)
            return read_text(path), 0

        self._start_import("open", work)

    def list_anki_decks(self) -> None:
        self._start_import("decks", lambda _check: deck_names())

    def open_anki(self, decks: list[str]) -> None:
        """Traz baralhos do Anki aberto."""

        def work(check: Callable[[], None]):
            def progress(message: str, done: int, total: int) -> None:
                check()
                self.import_progress.emit(message, done, total)

            result = Package(from_anki=True, has_progress=False)
            for path in fetch(decks, self._workdir, progress):
                package = read_package(path, self._workdir, check)
                result.add(package)
                result.has_progress |= package.has_progress
            return result, count_known(result, self._path)

        self._start_import("open", work)

    def import_package(self, package: Package | Callable[[], Package], options: ImportOptions) -> None:
        """Grava no app. Um arquivo de texto só vira pacote aqui, já fora da thread principal."""

        def work(check: Callable[[], None]):
            content = package() if callable(package) else package
            with self._media_lock:
                return run(content, options, self._path, self.import_progress.emit, check)

        self._start_import("run", work)

    def cancel_import(self) -> None:
        self._import += 1
        self.importing = False

    def finish_import(self) -> None:
        """Fecha a importação e apaga os arquivos temporários."""
        self.cancel_import()
        if self._folder is not None:
            self._folder.cleanup()
            self._folder = None

    @property
    def _workdir(self) -> Path:
        if self._folder is None:
            self._folder = tempfile.TemporaryDirectory(prefix="fluencia-", ignore_cleanup_errors=True)
        return Path(self._folder.name)

    def _start_import(self, kind: str, work: Callable) -> None:
        self._import += 1
        self.importing = True
        task = self._import
        folder = self._workdir  # criada aqui para que a thread só leia

        def check() -> None:
            if task != self._import:
                raise Cancelled

        def run_task() -> None:
            try:
                self._import_done.emit(task, kind, work(check), "")
            except Cancelled:
                pass
            except (ImportFailed, AnkiConnectError) as exc:
                self._import_done.emit(task, kind, None, str(exc))
            except OSError as exc:
                if folder.exists():
                    message = f"Não foi possível ler ou gravar um arquivo: {exc.strerror}."
                    self._import_done.emit(task, kind, None, message)
            except Exception:
                log.exception("Falha ao importar")
                self._import_done.emit(task, kind, None, "Falha ao importar. Os detalhes estão no log.")

        threading.Thread(target=run_task, daemon=True).start()

    def _on_import_done(self, task: int, kind: str, result, error: str) -> None:
        if kind == "run":
            self.store.refresh()
            self.changed.emit()
        if task == self._import:
            self.importing = False
            self.import_ready.emit(kind, result, error)

    def clean_media(self) -> None:
        """Depois de excluir notas, apaga os arquivos que nenhuma outra usa."""

        def work() -> None:
            with self._media_lock:
                connection = connect(self._path)
                connection.row_factory = sqlite3.Row
                try:
                    connection.execute(
                        "DELETE FROM notetypes WHERE id NOT IN"
                        " (SELECT notetype_id FROM notes WHERE notetype_id IS NOT NULL)"
                    )
                    media.remove_unused(CardStore(connection).used_media())
                except (sqlite3.Error, OSError) as exc:
                    log.warning("Limpeza da mídia: %s", exc)
                finally:
                    connection.close()

        threading.Thread(target=work, daemon=True).start()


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
