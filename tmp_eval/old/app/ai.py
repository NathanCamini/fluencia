import logging
import threading

from PySide6.QtCore import QObject, Qt, Signal

from .config import Config
from .llm import LLM, describe_error

log = logging.getLogger(__name__)


class AI(QObject):
    """Cliente de IA compartilhado pelas abas: preparo dos modelos locais e prioridade de uso."""

    status = Signal(str)  # andamento do preparo
    prepared = Signal(str)  # erro, ou vazio
    reserved_changed = Signal()

    translator_status = Signal(str)  # andamento do preparo do tradutor, erro ou vazio quando pronto

    _finished = Signal(str)
    _translator_finished = Signal(str)

    def __init__(self, cfg: Config):
        super().__init__()
        self.llm = LLM(cfg)
        self.cfg = cfg
        self.ready = False
        self.preparing = False
        self.error = ""
        self._reasons: set[str] = set()
        self.translator_ready = not self.llm.heavy_translator
        self.preparing_translator = False
        self._translator_finished.connect(self._on_translator_finished, Qt.ConnectionType.QueuedConnection)
        self._finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)

    @property
    def reserved(self) -> bool:
        """Há uma tarefa que o usuário está esperando: o trabalho de fundo deve ceder a vez."""
        return bool(self._reasons)

    def reserve(self, reason: str, active: bool) -> None:
        before = self.reserved
        self._reasons.add(reason) if active else self._reasons.discard(reason)
        if self.reserved != before:
            self.reserved_changed.emit()

    def prepare(self) -> None:
        if self.preparing:
            return
        self.preparing = True

        def work():
            try:
                self.llm.prepare(self.status.emit)
                self._finished.emit("")
            except Exception as exc:
                log.exception("Falha ao preparar a IA")
                self._finished.emit(describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_finished(self, error: str) -> None:
        self.preparing, self.ready, self.error = False, not error, error
        self.prepared.emit(error)

    def prepare_translator(self) -> None:
        """Baixa o modelo do livro, quando ele não é o mesmo da conversa, sem prender o resto do app."""
        if self.translator_ready or self.preparing_translator or not self.ready:
            return
        self.preparing_translator = True

        def work():
            try:
                self.llm.translator.prepare(self.translator_status.emit)
                self._translator_finished.emit("")
            except Exception as exc:
                log.warning("Tradutor do livro: %s", exc)
                self._translator_finished.emit(describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_translator_finished(self, error: str) -> None:
        self.preparing_translator, self.translator_ready = False, not error
        self.translator_status.emit(error)
