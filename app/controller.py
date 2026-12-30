import logging
import threading
from enum import Enum, auto

from PySide6.QtCore import QObject, Qt, Signal

from .ai import AI
from .audio import AudioCapture
from .db import Database
from .llm import SessionContext, describe_error
from .stt import SttWorker

log = logging.getLogger(__name__)


class State(Enum):
    LOADING = auto()
    IDLE = auto()
    SETUP = auto()  # aguardando tema e idioma
    EXTRACTING = auto()  # interpretando tema e idioma
    LIVE = auto()
    PAUSED = auto()  # microfone fechado, sessão aberta
    STOPPING = auto()  # transcrevendo as últimas frases


RUNNING = (State.SETUP, State.EXTRACTING, State.LIVE, State.PAUSED)
PAUSED_MESSAGE = "Em pausa, microfone desligado"
MIC_ERROR = "Não foi possível abrir o microfone. Verifique a permissão no Windows."
HINT = "Ouvindo. Diga o tema e o idioma."


class Controller(QObject):
    """Sessão de conversa: microfone, transcrição, sugestões e avaliação."""

    # Para a interface
    state_changed = Signal(object, str)
    speaking_changed = Signal(bool)
    transcript_changed = Signal(list, str)  # frases prontas, prévia da frase atual
    suggestions_changed = Signal(list)
    history_changed = Signal()
    review_delta = Signal(int, str)
    review_done = Signal(int, str)  # id, erro

    # Das threads de trabalho para a thread principal
    _ready = Signal(str)
    _progress = Signal(str)
    _audio = Signal(int, object)
    _preview_audio = Signal(int, object)
    _preview_text = Signal(int, str)
    _audio_error = Signal(int, str)
    _stop_requested = Signal(int)
    _setup_text = Signal(int, str, str)
    _context = Signal(int, object, str)
    _live_text = Signal(int, str, str)
    _drained = Signal(int)
    _suggesting_items = Signal(int, list)
    _suggested = Signal(int, list, str)
    _reviewed = Signal(int, str, str)

    def __init__(self, ai: AI, db: Database):
        super().__init__()
        cfg = ai.cfg
        self.db = db
        self.state = State.LOADING
        self.last_message = ""
        self.reviewing: set[int] = set()
        self._cfg = cfg
        self._token = 0  # identifica a sessão; resultados de sessões antigas são ignorados
        self._suggesting = False
        self._stt_ready = False
        self._reset()

        queued = Qt.ConnectionType.QueuedConnection
        self._ready.connect(self._on_ready, queued)
        self._progress.connect(self._on_progress, queued)
        self._audio.connect(self._on_audio, queued)
        self._preview_audio.connect(self._on_preview_audio, queued)
        self._preview_text.connect(self._on_preview_text, queued)
        self._audio_error.connect(self._on_audio_error, queued)
        self._stop_requested.connect(self._on_stop_requested, queued)
        self._setup_text.connect(self._on_setup_text, queued)
        self._context.connect(self._on_context, queued)
        self._live_text.connect(self._on_live_text, queued)
        self._drained.connect(self._on_drained, queued)
        self._suggesting_items.connect(self._on_suggesting_items, queued)
        self._suggested.connect(self._on_suggested, queued)
        self._reviewed.connect(self._on_reviewed, queued)

        self._ai, self._llm = ai, ai.llm
        ai.status.connect(self._on_progress, queued)
        ai.prepared.connect(self._settle)
        self._mic = AudioCapture(cfg.pause_ms, cfg.input_device)
        self._stt = SttWorker(
            cfg,
            self._ready.emit,
            lambda: self._progress.emit("Baixando o modelo de voz, só nesta primeira vez…"),
        )

    @property
    def live_session_id(self) -> int | None:
        return self._session_id

    # ---------- comandos da interface ----------

    def toggle(self) -> None:
        if self.state is State.IDLE:
            self.start()
        elif self.state in RUNNING:
            self.stop()

    def start(self) -> None:
        if self.state is not State.IDLE:
            return
        if not self._ai.ready:
            self._set(State.LOADING, "Preparando a IA…")
            self._ai.prepare()
            return
        self._token += 1
        self._reset()
        if not self._open_mic():
            self._set(State.IDLE, MIC_ERROR)
            return
        self.transcript_changed.emit([], "")
        self.suggestions_changed.emit([])
        self._set(State.SETUP, HINT)
        threading.Thread(target=self._warm_up, daemon=True).start()

    def _open_mic(self) -> bool:
        token = self._token
        try:
            self._mic.start(
                on_utterance=lambda audio: self._audio.emit(token, audio),
                on_preview=lambda audio: self._preview_audio.emit(token, audio),
                on_speaking=self.speaking_changed.emit,
                on_error=lambda message: self._audio_error.emit(token, message),
            )
            return True
        except Exception:
            log.exception("Falha ao abrir o microfone")
            return False

    def toggle_pause(self) -> None:
        if self.state is State.LIVE:
            self._mic.stop()  # a frase em andamento ainda é transcrita
            self.speaking_changed.emit(False)
            self._set(State.PAUSED, PAUSED_MESSAGE)
        elif self.state is State.PAUSED:
            if self._open_mic():
                self._set(State.LIVE, self._live_message())
            else:
                self._set(State.PAUSED, MIC_ERROR)

    def stop(self) -> None:
        if self.state not in RUNNING:
            return
        self._mic.stop()  # a última frase entra na fila antes do pedido de parada
        self.speaking_changed.emit(False)
        self._stop_requested.emit(self._token)

    def review(self, session_id: int) -> None:
        row = self.db.session(session_id)
        if row is None or session_id in self.reviewing:
            return
        self.reviewing.add(session_id)
        self._ai.reserve("avaliação", True)
        topic, language = row["topic"], row["language_name"]
        transcript = self.db.transcript(session_id)

        def work():
            try:
                text = self._llm.review(
                    topic, language, transcript, lambda d: self.review_delta.emit(session_id, d)
                )
                self._reviewed.emit(session_id, text, "")
            except Exception as exc:
                log.exception("Falha na avaliação")
                self._reviewed.emit(session_id, "", describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def review_request(self, session_id: int) -> str:
        """Pedido completo de avaliação, para colar em qualquer chat de IA."""
        row = self.db.session(session_id)
        transcript = self.db.transcript(session_id)
        return "\n\n".join(self._llm.review_prompt(row["topic"], row["language_name"], transcript))

    def shutdown(self) -> None:
        self._mic.stop()
        self._token += 1
        if self._session_id is not None:
            self.db.end_session(self._session_id)
            self._session_id = None

    # ---------- fluxo da sessão ----------

    def _reset(self) -> None:
        self._ctx: SessionContext | None = None
        self._session_id: int | None = None
        self._setup_speech = ""
        self._pending: list = []
        self._lines: list[str] = []
        self._asked: list[str] = []  # perguntas sugeridas nesta sessão
        self._stale = False  # há fala nova que as sugestões ainda não consideram
        self._mic_error = ""

    def _finish(self, message: str) -> None:
        self._token += 1
        self._session_id = None
        self._set(State.IDLE, f"{self._mic_error} {message}".strip())

    def _set(self, state: State, message: str) -> None:
        self.state = state
        self.last_message = message
        self._ai.reserve("conversa", state not in (State.LOADING, State.IDLE))
        self.state_changed.emit(state, message)

    def _on_ready(self, error: str) -> None:
        if error:
            self._set(State.LOADING, f"Não foi possível carregar o modelo de voz: {error}")
        else:
            self._stt_ready = True
            self._settle()

    def _settle(self, *_args) -> None:
        """Libera o início quando a voz e a IA terminam de carregar."""
        if not self._stt_ready or self.state not in (State.LOADING, State.IDLE):
            return
        if self._ai.preparing:
            self._set(State.LOADING, "Preparando a IA…")
        else:
            self._set(State.IDLE, self._ai.error or "Pronto")

    def _on_progress(self, message: str) -> None:
        if self.state is State.LOADING:
            self._set(State.LOADING, message)

    def _on_audio_error(self, token: int, message: str) -> None:
        if token == self._token and self.state is not State.IDLE:
            self._mic_error = message
            self.stop()

    def _on_audio(self, token: int, audio) -> None:
        if token != self._token:
            return
        if self.state in (State.LIVE, State.PAUSED):
            self._stt.submit(
                audio, self._ctx.language_code, lambda t, e: self._live_text.emit(token, t, e)
            )
        elif self.state is State.EXTRACTING:
            self._pending.append(audio)  # o idioma ainda não é conhecido
        elif self.state is State.SETUP:
            self._set(State.EXTRACTING, "Entendendo o tema e o idioma…")
            self._stt.submit(
                audio, self._cfg.native_code, lambda t, e: self._setup_text.emit(token, t, e)
            )

    def _on_preview_audio(self, token: int, audio) -> None:
        if token != self._token or self.state not in (State.SETUP, State.LIVE):
            return
        language = self._ctx.language_code if self._ctx else self._cfg.native_code
        self._stt.preview(audio, language, lambda t: self._preview_text.emit(token, t))

    def _on_preview_text(self, token: int, text: str) -> None:
        if token == self._token and self.state in (State.SETUP, State.LIVE):
            self.transcript_changed.emit(list(self._lines), text)

    def _resume(self, state: State, message: str) -> None:
        """Muda de estado e processa o que foi falado durante a espera."""
        self._set(state, message)
        pending, self._pending = self._pending, []
        for audio in pending:
            self._on_audio(self._token, audio)

    def _on_setup_text(self, token: int, text: str, error: str) -> None:
        if token != self._token or self.state is not State.EXTRACTING:
            return
        self.transcript_changed.emit([], text)  # o anúncio do tema fica visível até a primeira fala
        if not text:
            self._resume(State.SETUP, f"Falha na transcrição: {error}" if error else HINT)
            return
        self._setup_speech = f"{self._setup_speech} {text}".strip()
        speech = self._setup_speech

        def work():
            try:
                self._context.emit(token, self._llm.extract_context(speech), "")
            except Exception as exc:
                log.exception("Falha ao extrair o contexto")
                self._context.emit(token, None, describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_context(self, token: int, ctx: SessionContext | None, error: str) -> None:
        if token != self._token or self.state is not State.EXTRACTING:
            return
        if ctx is None:
            self._setup_speech = ""
            self._resume(State.SETUP, f"{error} Repita o tema e o idioma.")
        elif not ctx.topic:
            self._resume(State.SETUP, "Faltou o tema. Sobre o que você vai falar?")
        elif not ctx.language_code:
            self._resume(State.SETUP, f"Tema: {ctx.topic}. Em qual idioma você vai falar?")
        elif not self._stt.supports(ctx.language_code):
            self._setup_speech = ""
            name = ctx.language_name or ctx.language_code
            self._resume(State.SETUP, f"O modelo de voz não reconhece {name}. Diga o tema e outro idioma.")
        else:
            self._ctx = ctx
            self._session_id = self.db.create_session(
                ctx.topic, ctx.language_code, ctx.language_name or ctx.language_code
            )
            self._suggest()
            self._resume(State.LIVE, self._live_message())

    def _live_message(self) -> str:
        return f"{self._ctx.topic}, em {self._ctx.language_name}"

    def _on_live_text(self, token: int, text: str, error: str) -> None:
        if token != self._token or self._session_id is None:
            return
        if error:
            self.state_changed.emit(self.state, f"Falha na transcrição: {error}")
        if text:
            self._lines.append(text)
            self.db.add_utterance(self._session_id, text)
        self.transcript_changed.emit(list(self._lines), "")
        if not text:
            return
        if self.state in (State.LIVE, State.PAUSED):
            self._suggest()

    def _warm_up(self) -> None:
        try:
            self._llm.warm_up()
        except Exception:
            log.exception("Falha ao preparar a IA")  # reaparece para o usuário no próximo pedido

    def _suggest(self) -> None:
        """Um pedido por vez: falas que chegam durante a espera entram no pedido seguinte."""
        if self._suggesting:
            self._stale = True
            return
        self._suggesting, self._stale = True, False
        token, ctx = self._token, self._ctx
        transcript, asked = "\n".join(self._lines), self._asked[-5:]

        def work():
            try:
                items = self._llm.suggest(
                    ctx.topic,
                    ctx.language_name,
                    transcript,
                    asked,
                    lambda items: self._suggesting_items.emit(token, items),
                )
                self._suggested.emit(token, items, "")
            except Exception as exc:
                log.exception("Falha nas sugestões")
                self._suggested.emit(token, [], describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_suggesting_items(self, token: int, items: list) -> None:
        if token == self._token and self.state in (State.LIVE, State.PAUSED):
            self.suggestions_changed.emit(items)

    def _on_suggested(self, token: int, items: list, error: str) -> None:
        self._suggesting = False
        if self.state not in (State.LIVE, State.PAUSED):
            return
        if token != self._token:  # resposta de uma sessão anterior
            self._suggest()
            return
        if items:
            self._asked.append(items[0])
            self.suggestions_changed.emit(items)
            error = ""
        if self.state is State.LIVE:
            self.state_changed.emit(self.state, error or self._live_message())
        if self._stale:
            self._suggest()

    def _on_stop_requested(self, token: int) -> None:
        if token != self._token:
            return
        if self._session_id is None:
            self._finish("Encerrada antes de definir o tema e o idioma. Nada foi salvo.")
            return
        self._set(State.STOPPING, "Finalizando a transcrição…")
        self._stt.drain(lambda: self._drained.emit(token))

    def _on_drained(self, token: int) -> None:
        if token != self._token or self._session_id is None:
            return
        saved = self.db.end_session(self._session_id)
        self.suggestions_changed.emit([])
        self._finish("Sessão salva no histórico." if saved else "Nenhuma fala detectada. Nada foi salvo.")
        self.history_changed.emit()

    def _on_reviewed(self, session_id: int, text: str, error: str) -> None:
        self.reviewing.discard(session_id)
        self._ai.reserve("avaliação", bool(self.reviewing))
        if text:
            self.db.save_feedback(session_id, text)
        self.review_done.emit(session_id, error)
