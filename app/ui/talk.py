import html

from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtWidgets import QHBoxLayout, QTextBrowser, QVBoxLayout

from ..controller import RUNNING, Controller, State
from .theme import ACCENT, DOT_COLOR, MUTED, SOFT, TEXT
from .widgets import ActionButton, Dot, ElidedLabel, label, separator
from .window import Page, Panel

EXAMPLES = [
    "“Vou falar sobre minhas férias em inglês”",
    "“Quero treinar uma entrevista de emprego em espanhol”",
    "“Vou contar como foi o meu dia em francês”",
]


class TalkPage(Page):
    """Conversa: a fala no topo, as sugestões em lista e as ações no rodapé."""

    TITLE = "Conversa"
    SIZE = QSize(720, 398)
    MINIMUM = QSize(560, 376)

    def __init__(self, controller: Controller):
        super().__init__()
        self._controller = controller
        self._lines: list[str] = []
        self._preview = ""
        self._items: list[str] = []
        self._message = "Preparando o modelo de voz…"

        self.speech = QTextBrowser()
        self.speech.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.speech.document().setDocumentMargin(0)
        top = QVBoxLayout()
        top.setContentsMargins(22, 18, 14, 14)
        top.addWidget(self.speech)

        self.section = label("", "section")
        self.rows = [label(name="row") for _ in range(3)]
        for i, row in enumerate(self.rows):
            row.setProperty("first", i == 0)
        middle = QVBoxLayout()
        middle.setContentsMargins(10, 14, 10, 12)
        middle.setSpacing(2)
        self.section.setContentsMargins(12, 0, 12, 6)
        middle.addWidget(self.section)
        for row in self.rows:
            middle.addWidget(row)

        self.dot = Dot()
        self.status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self.compact = ActionButton("Compactar", "Ctrl M")
        self.pause = ActionButton("Pausar", "Espaço")
        self.toggle = ActionButton("Iniciar", "Enter", strong=True)
        footer = QHBoxLayout()
        footer.setContentsMargins(21, 8, 10, 8)
        footer.setSpacing(6)
        footer.addWidget(self.dot)
        footer.addSpacing(4)
        footer.addWidget(self.status, 1)
        for button in (self.compact, self.pause, self.toggle):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(top, 1)
        layout.addWidget(separator())
        layout.addLayout(middle)
        layout.addWidget(separator())
        layout.addLayout(footer)

        self.toggle.clicked.connect(controller.toggle)
        self.pause.clicked.connect(controller.toggle_pause)
        controller.state_changed.connect(self._on_state)
        controller.speaking_changed.connect(self._on_speaking)
        controller.transcript_changed.connect(self._on_transcript)
        controller.suggestions_changed.connect(self._on_suggestions)
        self._on_state(controller.state, self._message)

    def shortcuts(self):
        def always() -> bool:
            return True

        return [
            ("Return", self._start, always),
            ("Enter", self._start, always),
            ("Space", self._controller.toggle_pause, always),
            ("Escape", self._stop_or_hide, always),
        ]

    def _start(self) -> None:
        if self._controller.state is State.IDLE:
            self._controller.start()

    def _stop_or_hide(self) -> None:
        if self._controller.state in RUNNING:
            self._controller.stop()
        else:
            self.window().hide()

    def _on_state(self, state: State, message: str) -> None:
        self._message = message
        running = state not in (State.IDLE, State.LOADING)
        in_session = state in (State.LIVE, State.PAUSED)
        self.dot.set_color(DOT_COLOR[state])
        self.toggle.set_action("Encerrar" if running else "Iniciar", "Esc" if running else "Enter")
        self.toggle.setEnabled(state not in (State.LOADING, State.STOPPING))
        self.pause.set_action("Continuar" if state is State.PAUSED else "Pausar", "Espaço")
        self.pause.setVisible(in_session)
        self.status.show_text(message, SOFT if state in (State.LIVE, State.IDLE) else TEXT)
        self._render()

    def _on_speaking(self, speaking: bool) -> None:
        self.dot.set_color(ACCENT if speaking else DOT_COLOR[self._controller.state])

    def _on_transcript(self, lines: list[str], preview: str) -> None:
        self._lines, self._preview = lines, preview
        self._render()

    def _on_suggestions(self, items: list[str]) -> None:
        self._items = items
        self._render()

    def _render(self) -> None:
        state = self._controller.state
        empty = {
            State.LOADING: self._message,
            State.IDLE: "Sobre o que você quer falar?" if self._message == "Pronto" else self._message,
            State.LIVE: "Pode começar a falar.",
            State.PAUSED: "Em pausa.",
        }.get(state, "Diga o tema e o idioma.")
        self._show_speech(empty, listening=state in (State.SETUP, State.LIVE))
        if self._items or state in (State.LIVE, State.PAUSED, State.STOPPING):
            self._show_rows("Continue com", self._items, examples=False)
        else:
            self._show_rows("Exemplos do que dizer ao iniciar", EXAMPLES, examples=True)

    def _show_speech(self, empty: str, listening: bool) -> None:
        def paragraph(text: str, size: int, height: int, color: str, caret: str = "") -> str:
            return (
                f'<p style="margin:0; font-size:{size}px; line-height:{height}px; color:{color}">'
                f"{html.escape(text)}{caret}</p>"
            )

        lines = [*self._lines, self._preview] if self._preview else self._lines
        *earlier, current = lines or [""]
        caret = f'<span style="color:{ACCENT}">&nbsp;|</span>' if listening else ""
        parts = []
        if earlier:
            parts.append(paragraph(" ".join(earlier), 14, 21, MUTED))
            parts.append('<p style="margin:0; font-size:5px">&nbsp;</p>')
        parts.append(
            paragraph(current, 20, 28, TEXT, caret) if current else paragraph(empty, 20, 28, SOFT)
        )
        self.speech.setHtml("".join(parts))
        bar = self.speech.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _show_rows(self, title: str, items: list[str], examples: bool) -> None:
        self.section.setText(title)
        for i, row in enumerate(self.rows):
            row.setText(items[i] if i < len(items) else "")
            if row.property("example") != examples:
                row.setProperty("example", examples)
                row.style().unpolish(row)
                row.style().polish(row)


class CompactWindow(Panel):
    """Barra fina para usar sobre outros programas."""

    def __init__(self, controller: Controller, settings: QSettings, on_top: bool):
        super().__init__(settings, "compact", on_top)
        self._controller = controller
        self._spoken = ""
        self._items: list[str] = []
        self._message = ""
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMinimumWidth(640 + 2 * self.MARGIN)
        self.dot = Dot()
        self.speech = ElidedLabel(Qt.TextElideMode.ElideLeft, 18)
        self.expand = ActionButton("Expandir", "Ctrl M")
        self.pause = ActionButton("Pausar", "Espaço")
        self.toggle = ActionButton("Iniciar", "Enter", strong=True)
        top = QHBoxLayout()
        top.setContentsMargins(19, 9, 10, 9)
        top.setSpacing(6)
        top.addWidget(self.dot)
        top.addSpacing(6)
        top.addWidget(self.speech, 1)
        top.addWidget(self.expand)
        top.addWidget(self.pause)
        top.addWidget(self.toggle)
        self.chips = [label(name="chip") for _ in range(3)]
        bottom = QHBoxLayout()
        bottom.setContentsMargins(8, 8, 8, 8)
        bottom.setSpacing(6)
        for chip in self.chips:
            chip.setAlignment(Qt.AlignmentFlag.AlignTop)
            chip.setMinimumHeight(60)
            bottom.addWidget(chip, 1)
        self.body.addLayout(top)
        self.body.addWidget(separator())
        self.body.addLayout(bottom, 1)
        self.place(settings.value("compact_size") or QSize(1000, 128), 0.97)

        self.toggle.clicked.connect(controller.toggle)
        self.pause.clicked.connect(controller.toggle_pause)
        controller.state_changed.connect(self._on_state)
        controller.speaking_changed.connect(self._on_speaking)
        controller.transcript_changed.connect(self._on_transcript)
        controller.suggestions_changed.connect(self._on_suggestions)
        self._on_state(controller.state, "Preparando o modelo de voz…")

    def _on_state(self, state: State, message: str) -> None:
        self._message = message
        running = state not in (State.IDLE, State.LOADING)
        self.dot.set_color(DOT_COLOR[state])
        self.toggle.set_action("Encerrar" if running else "Iniciar", "Esc" if running else "Enter")
        self.toggle.setEnabled(state not in (State.LOADING, State.STOPPING))
        self.pause.set_action("Continuar" if state is State.PAUSED else "Pausar", "Espaço")
        self.pause.setVisible(state in (State.LIVE, State.PAUSED))
        self._render()

    def _on_speaking(self, speaking: bool) -> None:
        self.dot.set_color(ACCENT if speaking else DOT_COLOR[self._controller.state])

    def _on_transcript(self, lines: list[str], preview: str) -> None:
        self._spoken = preview or (lines[-1] if lines else "")
        self._render()

    def _on_suggestions(self, items: list[str]) -> None:
        self._items = items
        self._render()

    def _render(self) -> None:
        # Sem rodapé, os avisos ocupam o lugar da fala.
        state = self._controller.state
        if self._spoken and state in (State.LIVE, State.STOPPING):
            self.speech.show_text(self._spoken)
        else:
            self.speech.show_text(self._message, SOFT)
        items = self._items if state in (State.LIVE, State.PAUSED, State.STOPPING) else EXAMPLES
        for i, chip in enumerate(self.chips):
            chip.setText(items[i] if i < len(items) else "")
