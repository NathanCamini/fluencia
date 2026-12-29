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

    _finished = Signal(str)

    def __init__(self, cfg: Config):
        super().__init__()
        self.llm = LLM(cfg)
        self.cfg = cfg
        self.ready = False
        self.preparing = False
        self.error = ""
        self._reasons: set[str] = set()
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
