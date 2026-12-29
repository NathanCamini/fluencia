import html
import subprocess
from datetime import date, datetime, timedelta

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPixmap,
    QShortcut,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollBar,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .config import ENV_FILE
from .controller import RUNNING, Controller, State
from .hotkey import display
from .updater import Updater
from .version import VERSION

ACCENT, TEXT, SOFT, MUTED = "#4cc2ff", "#f3f3f3", "#b8b8b8", "#a8a8a8"
WAITING, IDLE, LISTENING = "#e0a84a", "#7a7a7a", "#2f7da6"
DOT_COLOR = {
    State.LOADING: WAITING,
    State.IDLE: IDLE,
    State.SETUP: LISTENING,
    State.EXTRACTING: WAITING,
    State.LIVE: LISTENING,
    State.PAUSED: WAITING,
    State.STOPPING: WAITING,
}
EXAMPLES = [
    "“Vou falar sobre minhas férias em inglês”",
    "“Quero treinar uma entrevista de emprego em espanhol”",
    "“Vou contar como foi o meu dia em francês”",
]
MONTHS = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro"
).split()

STYLE = f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 13px; color: {TEXT}; }}
#surface {{
    background: rgba(32, 32, 32, 248); border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 12px;
}}
#line {{ background: rgba(255, 255, 255, 24); }}
#section {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
#row {{ font-size: 17px; padding: 11px 12px; border-radius: 8px; }}
#row[first="true"] {{ background: rgba(255, 255, 255, 20); }}
#row[example="true"] {{ color: {SOFT}; font-size: 15px; background: transparent; }}
#chip {{ font-size: 15px; padding: 9px 12px; border-radius: 8px; background: rgba(255, 255, 255, 20); }}
#search {{ font-size: 17px; padding: 0 22px; background: transparent; border: 0; }}
QTextBrowser, QListWidget {{
    background: transparent; border: 0; outline: 0; selection-background-color: #2b5f7a;
}}
QScrollBar:vertical {{ width: 8px; background: transparent; }}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 50); border-radius: 4px; min-height: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    height: 0; background: transparent;
}}
QMenu {{ background: #262626; border: 1px solid #434343; padding: 4px; }}
QMenu::item {{ padding: 7px 26px; border-radius: 4px; }}
QMenu::item:selected {{ background: #3a3a3a; }}
QMenu::item:disabled {{ color: #858585; }}
QMenu::separator {{ height: 1px; background: #434343; margin: 4px 8px; }}
QMessageBox, QToolTip {{ background: #262626; }}
QMessageBox QPushButton {{
    background: #3a3a3a; border: 1px solid #505050; border-radius: 6px; padding: 6px 16px;
}}
"""


# ---------- peças visuais ----------


def dot_icon(color: str) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#202020"))
    painter.drawEllipse(2, 2, 60, 60)
    painter.setBrush(QColor(color))
    painter.drawEllipse(17, 17, 30, 30)
    painter.end()
    return QIcon(pixmap)


def label(text: str = "", name: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    widget.setIndent(0)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def separator(vertical: bool = False) -> QFrame:
    widget = QFrame()
    widget.setObjectName("line")
    widget.setFixedWidth(1) if vertical else widget.setFixedHeight(1)
    return widget


class ElidedLabel(QLabel):
    """Uma linha só; corta no começo ou no fim quando não cabe."""

    def __init__(self, mode: Qt.TextElideMode, pixels: int):
        super().__init__()
        self._mode = mode
        self._color = QColor(TEXT)
        self.setStyleSheet(f"font-size: {pixels}px;")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def show_text(self, text: str, color: str = TEXT) -> None:
        self._color = QColor(color)
        self.setText(text)
        self.setToolTip(text)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setPen(self._color)
        text = self.fontMetrics().elidedText(self.text(), self._mode, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


class ActionButton(QPushButton):
    """Botão discreto de rodapé, com o atalho ao lado."""

    def __init__(self, text: str, key: str = "", strong: bool = False):
        super().__init__(text)
        self._key = key
        self._strong = strong
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(text)

    def set_action(self, text: str, key: str = "") -> None:
        self._key = key
        self.setText(text)
        self.setAccessibleName(text)
        self.updateGeometry()

    def _fonts(self) -> tuple[QFont, QFont]:
        main, small = QFont(self.font()), QFont(self.font())
        main.setPixelSize(13)
        main.setWeight(QFont.Weight.DemiBold if self._strong else QFont.Weight.Normal)
        small.setPixelSize(12)
        return main, small

    def sizeHint(self) -> QSize:
        main, small = self._fonts()
        width = 20 + QFontMetrics(main).horizontalAdvance(self.text())
        if self._key:
            width += 20 + QFontMetrics(small).horizontalAdvance(self._key)
        return QSize(width, 32)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event) -> None:
        main, small = self._fonts()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if self.isEnabled() and (self.underMouse() or self.isDown()):
            painter.setBrush(QColor(255, 255, 255, 34 if self.isDown() else 22))
            painter.drawRoundedRect(self.rect(), 6, 6)
        if self.hasFocus():
            painter.setPen(QColor(ACCENT))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        color = QColor("#858585") if not self.isEnabled() else QColor(TEXT if self._strong else "#d8d8d8")
        painter.setFont(main)
        painter.setPen(color)
        painter.drawText(self.rect().adjusted(10, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self._key:
            width = QFontMetrics(small).horizontalAdvance(self._key) + 12
            chip = QRect(self.width() - width - 8, (self.height() - 20) // 2, width, 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 26))
            painter.drawRoundedRect(chip, 4, 4)
            painter.setFont(small)
            painter.setPen(color)
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, self._key)


class Dot(QWidget):
    def __init__(self):
        super().__init__()
        self._color = QColor(IDLE)
        self.setFixedSize(10, 10)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(1, 1, 8, 8)


class Panel(QWidget):
    """Janela sem moldura, com cantos arredondados e sombra. O WindowMover a arrasta e redimensiona."""

    MARGIN = 22  # espaço transparente ocupado pela sombra
    EDGE = 7

    def __init__(self, title: str, settings: QSettings, key: str, on_top: bool):
        super().__init__()
        self._settings, self._key = settings, key
        self.setWindowTitle(title)
        self.setWindowFlags(self._flags(on_top))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

        surface = QFrame()
        surface.setObjectName("surface")
        surface.setMouseTracking(True)
        shadow = QGraphicsDropShadowEffect(blurRadius=30, color=QColor(0, 0, 0, 130))
        shadow.setOffset(0, 6)
        surface.setGraphicsEffect(shadow)
        content = QWidget()  # irmão do fundo: o efeito de sombra não redesenha o texto
        content.setMouseTracking(True)
        grid = QGridLayout(self)
        grid.setContentsMargins(*[self.MARGIN] * 4)
        grid.addWidget(surface, 0, 0)
        grid.addWidget(content, 0, 0)
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(1, 1, 1, 1)
        self.body.setSpacing(0)

    @staticmethod
    def _flags(on_top: bool) -> Qt.WindowType:
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        return flags | Qt.WindowType.WindowStaysOnTopHint if on_top else flags

    def set_on_top(self, on_top: bool) -> None:
        visible = self.isVisible()
        self.setWindowFlags(self._flags(on_top))
        if visible:
            self.show()

    def place(self, width: int, height: int, vertical: float) -> None:
        """Restaura a última posição ou centraliza na horizontal."""
        self.resize(width + 2 * self.MARGIN, height + 2 * self.MARGIN)
        geometry = self._settings.value(f"{self._key}_geometry")
        if geometry and self.restoreGeometry(geometry):
            return
        area = QApplication.primaryScreen().availableGeometry()
        free = area.height() - self.height()
        self.move(area.center().x() - self.width() // 2, area.top() + int(free * vertical))

    def save_geometry(self) -> None:
        self._settings.setValue(f"{self._key}_geometry", self.saveGeometry())

    def edges_at(self, pos: QPoint) -> Qt.Edge:
        card = self.rect().adjusted(*[self.MARGIN] * 2, *[-self.MARGIN] * 2)
        edges = Qt.Edge(0)
        if abs(pos.x() - card.left()) <= self.EDGE:
            edges |= Qt.Edge.LeftEdge
        elif abs(pos.x() - card.right()) <= self.EDGE:
            edges |= Qt.Edge.RightEdge
        if abs(pos.y() - card.top()) <= self.EDGE:
            edges |= Qt.Edge.TopEdge
        elif abs(pos.y() - card.bottom()) <= self.EDGE:
            edges |= Qt.Edge.BottomEdge
        return edges

    def mouseMoveEvent(self, event) -> None:
        edges = self.edges_at(event.position().toPoint())
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            falling = edges in (
                Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
                Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
            )
            shape = Qt.CursorShape.SizeFDiagCursor if falling else Qt.CursorShape.SizeBDiagCursor
        elif horizontal:
            shape = Qt.CursorShape.SizeHorCursor
        elif vertical:
            shape = Qt.CursorShape.SizeVerCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        self.setCursor(shape)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.setFocus()  # nenhum botão começa selecionado

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()


class WindowMover(QObject):
    """Arrastar a partir de qualquer ponto move a janela; clicar sem arrastar segue normal."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._target: QWidget | None = None
        self._origin = QPoint()
        self._stamp = -1
        app.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            return self._press(watched, event)
        if kind == QEvent.Type.MouseButtonRelease:
            self._target = None
        elif kind == QEvent.Type.MouseMove and self._target is not None:
            return self._move(event)
        return False

    def _press(self, watched, event) -> bool:
        if not isinstance(watched, QWidget) or event.timestamp() == self._stamp:
            return False  # o mesmo clique, repassado ao elemento de fora
        self._stamp, self._target = event.timestamp(), None
        window = watched.window()
        if not isinstance(window, Panel):
            return False
        position = event.globalPosition().toPoint()
        edges = window.edges_at(window.mapFromGlobal(position))
        if edges:
            window.windowHandle().startSystemResize(edges)
            return True
        editing = isinstance(watched.parent(), QTextBrowser) and not watched.parent().isReadOnly()
        if not isinstance(watched, QScrollBar) and not editing:
            self._target, self._origin = watched, position
        return False

    def _move(self, event) -> bool:
        distance = (event.globalPosition().toPoint() - self._origin).manhattanLength()
        if event.buttons() & Qt.MouseButton.LeftButton and distance >= QApplication.startDragDistance():
            target, self._target = self._target, None
            # Solta o elemento fora dele, para que um botão arrastado não conte como clicado.
            release = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(-1, -1),
                event.globalPosition(),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(target, release)
            target.window().windowHandle().startSystemMove()
        return True  # sem isto, o arraste selecionaria texto ou itens


# ---------- sessão ----------


class PaletteWindow(Panel):
    """Janela principal: a fala no topo, as sugestões em lista e as ações no rodapé."""

    def __init__(self, settings: QSettings, on_top: bool):
        super().__init__("Fluência", settings, "palette", on_top)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMinimumSize(560 + 2 * self.MARGIN, 330 + 2 * self.MARGIN)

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
        self.update_button = ActionButton("Atualizar", strong=True)
        self.update_button.hide()
        self.history = ActionButton("Histórico", "Ctrl H")
        self.history.setToolTip("Ctrl H")
        self.compact = ActionButton("Compactar", "Ctrl M")
        self.compact.setToolTip("Ctrl M")
        self.pause = ActionButton("Pausar", "Espaço")
        self.toggle = ActionButton("Iniciar", "Enter", strong=True)
        footer = QHBoxLayout()
        footer.setContentsMargins(21, 8, 10, 8)
        footer.setSpacing(6)
        footer.addWidget(self.dot)
        footer.addSpacing(4)
        footer.addWidget(self.status, 1)
        for button in (self.update_button, self.history, self.compact, self.pause, self.toggle):
            footer.addWidget(button)

        self.body.addLayout(top, 1)
        self.body.addWidget(separator())
        self.body.addLayout(middle)
        self.body.addWidget(separator())
        self.body.addLayout(footer)
        self.place(720, 352, 0.3)

    def show_speech(self, lines: list[str], preview: str, empty: str, listening: bool) -> None:
        def paragraph(text: str, size: int, height: int, color: str, caret: str = "") -> str:
            return (
                f'<p style="margin:0; font-size:{size}px; line-height:{height}px; color:{color}">'
                f"{html.escape(text)}{caret}</p>"
            )

        *earlier, current = [*lines, preview] if preview else (lines or [""])
        caret = f'<span style="color:{ACCENT}">&nbsp;|</span>' if listening else ""
        parts = [paragraph(" ".join(earlier), 14, 21, MUTED) + '<p style="margin:0; font-size:5px">&nbsp;</p>'] if earlier else []
        parts.append(paragraph(current, 20, 28, TEXT, caret) if current else paragraph(empty, 20, 28, SOFT))
        self.speech.setHtml("".join(parts))
        bar = self.speech.verticalScrollBar()
        bar.setValue(bar.maximum())

    def show_rows(self, title: str, items: list[str], examples: bool) -> None:
        self.section.setText(title)
        for i, row in enumerate(self.rows):
            row.setText(items[i] if i < len(items) else "")
            if row.property("example") != examples:
                row.setProperty("example", examples)
                row.style().unpolish(row)
                row.style().polish(row)


class CompactWindow(Panel):
    """Barra fina para usar sobre outros programas."""

    def __init__(self, settings: QSettings, on_top: bool):
        super().__init__("Fluência", settings, "compact", on_top)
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
        self.place(1000, 128, 0.97)

    def show_chips(self, items: list[str]) -> None:
        for i, chip in enumerate(self.chips):
            chip.setText(items[i] if i < len(items) else "")


class Shell(QObject):
    """Liga o controlador às duas formas da janela e decide qual está visível."""

    def __init__(self, controller: Controller, settings: QSettings, history: "HistoryWindow", updater: Updater):
        super().__init__()
        self._controller = controller
        self._updater = updater
        self._history = history
        self._settings = settings
        self.on_top = settings.value("on_top", True, bool)
        self.palette = PaletteWindow(settings, self.on_top)
        self.bar = CompactWindow(settings, self.on_top)
        self._compact = settings.value("compact", False, bool)
        self._lines: list[str] = []
        self._preview = ""
        self._items: list[str] = []
        self._message = "Preparando o modelo de voz…"

        self.palette.history.clicked.connect(history.open)
        self.palette.compact.clicked.connect(self.switch)
        self.bar.expand.clicked.connect(self.switch)
        for window in (self.palette, self.bar):
            window.installEventFilter(self)
            window.toggle.clicked.connect(controller.toggle)
            window.pause.clicked.connect(controller.toggle_pause)
            for keys, action in (
                ("Return", self._start),
                ("Enter", self._start),
                ("Escape", self._escape),
                ("Ctrl+H", history.open),
                ("Space", controller.toggle_pause),
                ("Ctrl+M", self.switch),
            ):
                QShortcut(QKeySequence(keys), window, activated=action)

        controller.state_changed.connect(self._on_state)
        controller.speaking_changed.connect(self._on_speaking)
        controller.transcript_changed.connect(self._on_transcript)
        controller.suggestions_changed.connect(self._on_suggestions)
        self.palette.update_button.clicked.connect(updater.download)
        updater.found.connect(lambda _: self._refresh())
        updater.progress.connect(self._on_update_progress)
        updater.failed.connect(self._on_update_failed)
        updater.downloaded.connect(self._install_update)
        self._on_state(controller.state, self._message)

    @property
    def window(self) -> Panel:
        return self.bar if self._compact else self.palette

    def switch(self) -> None:
        visible = self.window.isVisible()
        self.window.hide()
        self._compact = not self._compact
        self._settings.setValue("compact", self._compact)
        if visible:
            self.window.show()
            self.window.activateWindow()

    def eventFilter(self, _watched, event) -> bool:
        if event.type() == QEvent.Type.WindowActivate and self._history.isVisible():
            self._history.raise_()  # o histórico continua na frente mesmo ao clicar nesta janela
        return False

    def toggle_visible(self) -> None:
        # Sem "Sempre visível", a janela pode estar aberta atrás de outra: nesse caso, traz para a frente.
        in_front = self.on_top or self.window.isActiveWindow() or self._history.isActiveWindow()
        if self.window.isVisible() and in_front:
            self.window.hide()
            self._history.hide()
        else:
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()

    def set_on_top(self, on_top: bool) -> None:
        self.on_top = on_top
        self._settings.setValue("on_top", on_top)
        for window in (self.palette, self.bar):
            window.set_on_top(on_top)

    def save_geometry(self) -> None:
        for window in (self.palette, self.bar):
            window.save_geometry()

    def _start(self) -> None:
        if self._controller.state is State.IDLE:
            self._controller.start()

    def _escape(self) -> None:
        if self._controller.state in RUNNING:
            self._controller.stop()
        else:
            self.window.hide()

    def _on_state(self, state: State, message: str) -> None:
        self._message = message
        running = state not in (State.IDLE, State.LOADING)
        for window in (self.palette, self.bar):
            window.dot.set_color(DOT_COLOR[state])
            window.toggle.set_action("Encerrar" if running else "Iniciar", "Esc" if running else "Enter")
            window.toggle.setEnabled(state not in (State.LOADING, State.STOPPING))
            window.pause.set_action("Continuar" if state is State.PAUSED else "Pausar", "Espaço")
            window.pause.setVisible(state in (State.LIVE, State.PAUSED))
        # Com o botão de pausa na tela, os atalhos secundários dão lugar ao texto do rodapé.
        in_session = state in (State.LIVE, State.PAUSED)
        self.palette.history.set_action("Histórico", "" if in_session else "Ctrl H")
        self.palette.compact.set_action("Compactar", "" if in_session else "Ctrl M")
        self.palette.update_button.setVisible(bool(self._updater.version) and state is State.IDLE)
        self.palette.update_button.setEnabled(not self._updater.busy)
        self.palette.update_button.setToolTip(f"Baixa e instala a versão {self._updater.version}")
        self.palette.status.show_text(message, SOFT if state in (State.LIVE, State.IDLE) else TEXT)
        self._render()

    def _refresh(self) -> None:
        self._on_state(self._controller.state, self._message)

    def _on_update_progress(self, message: str) -> None:
        self.palette.update_button.setEnabled(False)
        if self._controller.state is State.IDLE:
            self.palette.status.show_text(message)

    def _on_update_failed(self, message: str) -> None:
        self._refresh()
        if self._controller.state is State.IDLE:
            self.palette.status.show_text(message)

    def _install_update(self) -> None:
        """Só reinicia o app quando não há nada em andamento; senão, o botão continua disponível."""
        self._refresh()
        if self._controller.state is not State.IDLE:
            return
        if self._controller.reviewing or self._history.editing:
            self.palette.status.show_text("Termine a avaliação ou a edição para atualizar.")
            return
        try:
            self._updater.install()
        except OSError:
            self.palette.status.show_text("Não foi possível abrir a atualização. Tente de novo.")
            return
        QApplication.exit(0)

    def _on_speaking(self, speaking: bool) -> None:
        color = ACCENT if speaking else DOT_COLOR[self._controller.state]
        for window in (self.palette, self.bar):
            window.dot.set_color(color)

    def _on_transcript(self, lines: list[str], preview: str) -> None:
        self._lines, self._preview = lines, preview
        self._render()

    def _on_suggestions(self, items: list[str]) -> None:
        self._items = items
        self._render()

    def _render(self) -> None:
        state = self._controller.state
        live = state in (State.LIVE, State.PAUSED, State.STOPPING)
        listening = state in (State.SETUP, State.LIVE)
        empty = {
            State.LOADING: self._message,
            State.IDLE: "Sobre o que você quer falar?" if self._message == "Pronto" else self._message,
            State.LIVE: "Pode começar a falar.",
            State.PAUSED: "Em pausa.",
        }.get(state, "Diga o tema e o idioma.")
        self.palette.show_speech(self._lines, self._preview, empty, listening)
        if live or self._items:
            self.palette.show_rows("Continue com", self._items, examples=False)
        else:
            self.palette.show_rows("Exemplos do que dizer ao iniciar", EXAMPLES, examples=True)

        # Na barra não há rodapé: avisos de preparação ocupam o lugar da fala.
        spoken = self._preview or (self._lines[-1] if self._lines else "")
        if live and spoken and state is not State.PAUSED:
            self.bar.speech.show_text(spoken)
        else:
            self.bar.speech.show_text(self._message, SOFT)
        self.bar.show_chips(self._items if live else EXAMPLES)


# ---------- histórico ----------


def show_markdown(view: QTextBrowser, text: str) -> None:
    """Aplica o visual do app: títulos discretos, erro riscado em cinza e correção em destaque."""
    view.setMarkdown(text)
    block = view.document().begin()
    while block.isValid():
        cursor = QTextCursor(block)
        spacing = QTextBlockFormat()
        spacing.setLineHeight(130, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        heading = bool(block.blockFormat().headingLevel())
        spacing.setTopMargin((18 if block.blockNumber() else 0) if heading else 2)
        spacing.setBottomMargin(6)
        ranges = []
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            ranges.append((fragment.position(), fragment.length(), fragment.charFormat()))
            it += 1
        correction = any(style.fontStrikeOut() for *_, style in ranges)
        if correction:
            spacing.setTopMargin(10)
            spacing.setBottomMargin(0)
        cursor.mergeBlockFormat(spacing)
        for position, length, style in ranges:
            change = QTextCharFormat()
            if heading:
                change.setProperty(QTextFormat.Property.FontSizeAdjustment, 0)
                change.setProperty(QTextFormat.Property.FontPixelSize, 12)
                change.setForeground(QColor(MUTED))
            elif style.fontStrikeOut():
                change.setForeground(QColor(MUTED))
            elif correction and style.fontWeight() > QFont.Weight.Normal:
                change.setForeground(QColor(ACCENT))
            else:
                continue
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(change)
        block = block.next()


def friendly_date(value: str) -> str:
    when = datetime.fromisoformat(value)
    if when.date() == date.today():
        return f"hoje às {when:%H:%M}"
    if when.date() == date.today() - timedelta(days=1):
        return f"ontem às {when:%H:%M}"
    year = "" if when.year == date.today().year else f" de {when.year}"
    return f"{when.day} de {MONTHS[when.month - 1]}{year}"


class SessionDelegate(QStyledItemDelegate):
    SUBTITLE = Qt.ItemDataRole.UserRole + 1

    def sizeHint(self, _option, _index) -> QSize:
        return QSize(0, 58)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = option.rect.adjusted(0, 1, 0, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 26 if selected else 12))
            painter.drawRoundedRect(area, 8, 8)
        font = QFont(option.font)
        for pixels, color, top, text in (
            (14, TEXT, 8, index.data()),
            (12, SOFT if selected else MUTED, 30, index.data(self.SUBTITLE)),
        ):
            font.setPixelSize(pixels)
            painter.setFont(font)
            painter.setPen(QColor(color))
            line = QRect(area.left() + 12, area.top() + top, area.width() - 24, 20)
            fitted = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, line.width())
            painter.drawText(line, Qt.AlignmentFlag.AlignVCenter, fitted)
        painter.restore()


class HistoryWindow(Panel):
    def __init__(self, controller: Controller, settings: QSettings):
        super().__init__("Fluência – Histórico", settings, "history", on_top=True)
        self._controller = controller
        self._drafts: dict[int, str] = {}  # avaliações em andamento
        self._errors: dict[int, str] = {}
        self._showing_transcript = False
        self._editing = False
        self.setMinimumSize(760 + 2 * self.MARGIN, 420 + 2 * self.MARGIN)

        self._search = QLineEdit()
        self._search.setObjectName("search")
        self._search.setPlaceholderText("Buscar por tema ou idioma")
        self._search.setFixedHeight(56)
        self._search.textChanged.connect(self.reload)

        self._list = QListWidget()
        self._list.setItemDelegate(SessionDelegate(self._list))
        self._list.setMouseTracking(True)
        self._list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.setFixedWidth(280)
        self._list.currentItemChanged.connect(self._on_selected)
        left = QVBoxLayout()
        left.setContentsMargins(10, 10, 10, 10)
        left.addWidget(self._list)

        self._detail = QTextBrowser()
        self._detail.setStyleSheet("font-size: 14px;")
        right = QVBoxLayout()
        right.setContentsMargins(24, 18, 12, 12)
        right.addWidget(self._detail)

        middle = QHBoxLayout()
        middle.setSpacing(0)
        middle.addLayout(left)
        middle.addWidget(separator(vertical=True))
        middle.addLayout(right, 1)

        self._status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._view = ActionButton("Ver transcrição")
        self._view.clicked.connect(self._switch_view)
        self._edit = ActionButton("Editar")
        self._edit.setToolTip("Corrige o que o app entendeu errado antes de avaliar")
        self._edit.clicked.connect(self._start_editing)
        self._copy = ActionButton("Copiar")
        self._copy.clicked.connect(self._copy_text)
        self._request = ActionButton("Copiar pedido")
        self._request.setToolTip("Copia o pedido de avaliação para colar em um chat de IA")
        self._request.clicked.connect(self._copy_request)
        self._cancel = ActionButton("Cancelar", "Esc")
        self._cancel.clicked.connect(self._stop_editing)
        self._save = ActionButton("Salvar", "Ctrl S", strong=True)
        self._save.clicked.connect(self._save_edit)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_edit)
        self._delete = ActionButton("Excluir")
        self._delete.clicked.connect(self._delete_current)
        self._confirm = QTimer(self, singleShot=True, interval=4000)
        self._confirm.timeout.connect(lambda: self._delete.set_action("Excluir"))
        self._review = ActionButton("Avaliar", strong=True)
        self._review.clicked.connect(self._start_review)
        self._close = ActionButton("Fechar", "Esc")
        self._close.clicked.connect(self.hide)
        QShortcut(QKeySequence("Escape"), self, activated=self._escape)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 8, 10, 8)
        footer.setSpacing(4)
        footer.addWidget(self._status, 1)
        self._reading = (self._view, self._edit, self._copy, self._request, self._delete, self._review, self._close)
        self._writing = (self._cancel, self._save)
        for button in (*self._reading, *self._writing):
            footer.addWidget(button)

        self.body.addWidget(self._search)
        self.body.addWidget(separator())
        self.body.addLayout(middle, 1)
        self.body.addWidget(separator())
        self.body.addLayout(footer)
        self.place(940, 540, 0.4)

        controller.history_changed.connect(self.reload)
        controller.review_delta.connect(self._on_delta)
        controller.review_done.connect(self._on_done)

    def open(self) -> None:
        self.reload()
        self.show()
        self.raise_()
        self.activateWindow()
        self._search.setFocus()

    def _current_id(self) -> int | None:
        item = self._list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def reload(self) -> None:
        if self._editing:
            return  # a lista é atualizada ao terminar a edição
        selected = self._current_id()
        words = self._search.text().casefold().split()
        self._list.blockSignals(True)
        self._list.clear()
        for row in self._controller.db.sessions():
            searchable = f"{row['topic']} {row['language_name']}".casefold()
            if row["id"] == self._controller.live_session_id or not all(w in searchable for w in words):
                continue
            language = row["language_name"]
            item = QListWidgetItem(row["topic"])
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            item.setData(
                SessionDelegate.SUBTITLE,
                f"{language[:1].upper()}{language[1:]}, {friendly_date(row['started_at'])}",
            )
            self._list.addItem(item)
            if row["id"] == selected:
                self._list.setCurrentItem(item)
        if self._list.currentItem() is None and self._list.count():
            self._list.setCurrentRow(0)
        self._list.blockSignals(False)
        if self._current_id() != selected:
            self._on_selected()
        else:
            self._show_current()

    def _on_selected(self, *_args) -> None:
        session_id = self._current_id()
        row = self._controller.db.session(session_id) if session_id is not None else None
        reviewed = row is not None and (row["feedback"] or session_id in self._controller.reviewing)
        self._showing_transcript = not reviewed
        self._show_current()

    def _show_current(self) -> None:
        if self._editing:
            return
        session_id = self._current_id()
        row = self._controller.db.session(session_id) if session_id is not None else None
        busy = session_id in self._controller.reviewing
        for button in (self._review, self._delete):
            button.setEnabled(row is not None and not busy)
        for button in self._reading:
            button.show()
        for button in self._writing:
            button.hide()
        self._edit.setVisible(self._showing_transcript)
        self._request.setVisible(not self._showing_transcript)
        self._edit.setEnabled(row is not None and not busy)
        for button in (self._view, self._copy, self._request):
            button.setEnabled(row is not None)
        self._copy.set_action("Copiar")
        self._request.set_action("Copiar pedido")
        self._delete.set_action("Excluir")
        self._confirm.stop()
        if row is None:
            searching = bool(self._search.text().strip())
            self._detail.setPlainText(
                "Nenhuma sessão encontrada." if searching else "Suas sessões aparecem aqui depois do primeiro treino."
            )
            self._status.show_text("")
            return
        self._view.set_action("Ver avaliação" if self._showing_transcript else "Ver transcrição")
        self._review.set_action("Avaliando…" if busy else "Avaliar de novo" if row["feedback"] else "Avaliar")
        if busy:
            self._status.show_text("Avaliando sua fala…", SOFT)
        elif row["feedback"]:
            self._status.show_text(f"Avaliada {friendly_date(row['reviewed_at'])}", SOFT)
        else:
            self._status.show_text("Ainda não avaliada", SOFT)
        if self._showing_transcript:
            self._detail.setPlainText(self._controller.db.transcript(session_id))
        elif busy:
            show_markdown(self._detail, self._drafts.get(session_id) or "Lendo sua fala…")
        elif session_id in self._errors:
            self._detail.setPlainText(self._errors[session_id])
        else:
            show_markdown(self._detail, row["feedback"] or "Clique em **Avaliar** para receber as correções.")

    def _switch_view(self) -> None:
        self._showing_transcript = not self._showing_transcript
        self._show_current()

    def _start_review(self) -> None:
        session_id = self._current_id()
        if session_id is None:
            return
        self._drafts.pop(session_id, None)
        self._errors.pop(session_id, None)
        self._controller.review(session_id)
        self._showing_transcript = False
        self._show_current()

    def _copy_text(self) -> None:
        QApplication.clipboard().setText(self._detail.toPlainText())
        self._copy.set_action("Copiado")

    def _copy_request(self) -> None:
        session_id = self._current_id()
        if session_id is not None:
            QApplication.clipboard().setText(self._controller.review_request(session_id))
            self._request.set_action("Copiado")

    @property
    def editing(self) -> bool:
        return self._editing

    def _escape(self) -> None:
        self._stop_editing() if self._editing else self.hide()

    def _set_editing(self, editing: bool) -> None:
        self._editing = editing
        self._detail.setReadOnly(not editing)
        self._list.setEnabled(not editing)
        self._search.setEnabled(not editing)
        for button in self._reading:
            button.setVisible(not editing)
        for button in self._writing:
            button.setVisible(editing)

    def _start_editing(self) -> None:
        self._set_editing(True)
        self._status.show_text("Uma frase por linha. Corrija só o que o app entendeu errado.")
        self._detail.setFocus()

    def _stop_editing(self) -> None:
        self._set_editing(False)
        self.reload()

    def _save_edit(self) -> None:
        session_id = self._current_id()
        if not self._editing or session_id is None:
            return
        lines = [line.strip() for line in self._detail.toPlainText().splitlines() if line.strip()]
        if not lines:
            self._status.show_text("A transcrição não pode ficar vazia.")
            return
        self._controller.db.replace_transcript(session_id, lines)
        self._stop_editing()
        reviewed = self._controller.db.session(session_id)["feedback"]
        self._status.show_text(
            "Transcrição salva. Avalie de novo para atualizar as correções." if reviewed else "Transcrição salva."
        )

    def _on_delta(self, session_id: int, text: str) -> None:
        self._drafts[session_id] = self._drafts.get(session_id, "") + text
        if session_id == self._current_id() and not self._showing_transcript:
            bar = self._detail.verticalScrollBar()
            position = bar.value()
            show_markdown(self._detail, self._drafts[session_id])
            bar.setValue(position)

    def _on_done(self, session_id: int, error: str) -> None:
        self._drafts.pop(session_id, None)
        if error:
            self._errors[session_id] = error
        position = self._detail.verticalScrollBar().value()
        self.reload()
        if session_id == self._current_id():
            self._detail.verticalScrollBar().setValue(position)

    def _delete_current(self) -> None:
        session_id = self._current_id()
        if session_id is None:
            return
        if not self._confirm.isActive():  # o segundo clique confirma
            self._delete.set_action("Excluir de vez?")
            self._confirm.start()
            return
        self._confirm.stop()
        self._controller.db.delete_session(session_id)
        self.reload()


# ---------- bandeja ----------


class Tray(QSystemTrayIcon):
    def __init__(self, controller: Controller, shell: Shell, history: HistoryWindow, hotkey: str, updater: Updater):
        super().__init__(dot_icon(WAITING))
        self._shell = shell
        self._menu = QMenu()
        self._toggle = self._menu.addAction("Iniciar", controller.toggle)
        self._pause = self._menu.addAction("Pausar", controller.toggle_pause)
        shortcut = f"\t{display(hotkey)}" if hotkey else ""
        self._menu.addAction(f"Mostrar ou ocultar{shortcut}", shell.toggle_visible)
        self._menu.addAction("Histórico", history.open)
        self._menu.addSeparator()
        on_top = self._menu.addAction("Sempre visível")
        on_top.setCheckable(True)
        on_top.setChecked(shell.on_top)
        on_top.toggled.connect(shell.set_on_top)
        self._menu.addAction("Configurações", lambda: subprocess.Popen(["notepad.exe", str(ENV_FILE)]))
        self._update = self._menu.addAction("Procurar atualização", lambda: updater.check(asked=True))
        self._update.setVisible(updater.supported())
        updater.found.connect(lambda version: self._offer(updater, version))
        updater.current.connect(lambda: self.warn(f"Você já tem a versão mais recente ({VERSION})."))
        updater.failed.connect(self.warn)
        self._menu.addSeparator()
        # exit, e não quit: quit pergunta às janelas, que recusam fechar para continuar na bandeja
        self.quit_action = self._menu.addAction("Sair", lambda: QApplication.exit(0))
        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)
        controller.state_changed.connect(self._on_state)
        self._on_state(controller.state, "Preparando o modelo de voz…")

    def _offer(self, updater: Updater, version: str) -> None:
        self._update.setText(f"Atualizar para a versão {version}")
        self._update.triggered.disconnect()
        self._update.triggered.connect(updater.download)
        self.warn(f"A versão {version} está disponível. Clique em Atualizar na janela do Fluência.")

    def warn(self, message: str) -> None:
        self.showMessage("Fluência", message, self.icon(), 10_000)

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._shell.toggle_visible()

    def _on_state(self, state: State, message: str) -> None:
        self.setIcon(dot_icon(DOT_COLOR[state]))
        self.setToolTip(f"Fluência – {message}"[:120])
        self._toggle.setText("Iniciar" if state in (State.IDLE, State.LOADING) else "Encerrar")
        self._toggle.setEnabled(state not in (State.LOADING, State.STOPPING))
        self._pause.setText("Continuar" if state is State.PAUSED else "Pausar")
        self._pause.setVisible(state in (State.LIVE, State.PAUSED))
