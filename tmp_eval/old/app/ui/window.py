from collections.abc import Callable

from PySide6.QtCore import QEvent, QMargins, QObject, QPoint, QPointF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QMouseEvent, QShortcut
from PySide6.QtWidgets import (
    QAbstractSlider,
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .widgets import ActionButton, TabButton, label, separator


def _card(window: QWidget, margin: int) -> QVBoxLayout:
    """Fundo arredondado com sombra; devolve o layout do conteúdo."""
    window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    surface = QFrame()
    surface.setObjectName("surface")
    surface.setMouseTracking(True)
    shadow = QGraphicsDropShadowEffect(blurRadius=30, color=QColor(0, 0, 0, 130))
    shadow.setOffset(0, 6)
    surface.setGraphicsEffect(shadow)
    content = QWidget()  # irmão do fundo: o efeito de sombra não redesenha o texto
    content.setMouseTracking(True)
    grid = QGridLayout(window)
    grid.setContentsMargins(*[margin] * 4)
    grid.addWidget(surface, 0, 0)
    grid.addWidget(content, 0, 0)
    body = QVBoxLayout(content)
    body.setContentsMargins(1, 1, 1, 1)
    body.setSpacing(0)
    return body


class Panel(QWidget):
    """Janela sem moldura, com cantos arredondados e sombra. O WindowMover a arrasta e redimensiona."""

    MARGIN = 22  # espaço transparente ocupado pela sombra
    EDGE = 7

    def __init__(self, settings: QSettings, key: str, on_top: bool):
        super().__init__()
        self._settings, self._key = settings, key
        self.setWindowTitle("Fluencia")
        self.setWindowFlags(self._flags(on_top))
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.body = _card(self, self.MARGIN)

    @staticmethod
    def _flags(on_top: bool) -> Qt.WindowType:
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        return flags | Qt.WindowType.WindowStaysOnTopHint if on_top else flags

    def set_on_top(self, on_top: bool) -> None:
        visible = self.isVisible()
        self.setWindowFlags(self._flags(on_top))
        if visible:
            self.show()

    def place(self, size: QSize, vertical: float) -> None:
        """Volta à última posição, se ainda estiver em uma tela, ou centraliza na horizontal."""
        self.resize(size.grownBy(self._margins()))
        position = self._settings.value(f"{self._key}_position")
        if position is not None and QApplication.screenAt(position + QPoint(80, 60)):
            self.move(position)
            return
        area = QApplication.primaryScreen().availableGeometry()
        free = area.height() - self.height()
        self.move(area.center().x() - self.width() // 2, area.top() + int(free * vertical))

    def save_geometry(self) -> None:
        self._settings.setValue(f"{self._key}_position", self.pos())
        self._settings.setValue(f"{self._key}_size", self.card_size())

    def _margins(self) -> QMargins:
        return QMargins(*[self.MARGIN] * 4)

    def card_size(self) -> QSize:
        """Tamanho visível, sem a sombra."""
        return self.size().shrunkBy(self._margins())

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
        MOVER.watch(self)
        self.setFocus()  # nenhum botão começa selecionado

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()


class WindowMover(QObject):
    """Arrastar a partir de qualquer ponto move a janela; clicar sem arrastar segue normal.

    Observa só os elementos das janelas do app. Um filtro no QApplication inteiro receberia também os objetos
    internos do motor de páginas, que o Python não consegue representar, e derrubaria o app.
    """

    def __init__(self):
        super().__init__()
        self._target: QWidget | None = None
        self._origin = QPoint()
        self._stamp = -1

    def watch(self, widget: QWidget) -> None:
        if widget.inherits("QWebEngineView"):
            return
        widget.installEventFilter(self)
        for child in widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if not child.isWindow():
                self.watch(child)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.ChildPolished:  # criado depois que a janela já estava aberta
            child = event.child()
            if isinstance(child, QWidget) and not child.isWindow():
                self.watch(child)
            return False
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
        if not isinstance(window, (Panel, Dialog)):
            return False
        position = event.globalPosition().toPoint()
        edges = window.edges_at(window.mapFromGlobal(position)) if isinstance(window, Panel) else None
        if edges:
            window.windowHandle().startSystemResize(edges)
            return True
        field = watched.parent()
        editing = (
            isinstance(field, QPlainTextEdit)
            or (isinstance(field, QTextBrowser) and not field.isReadOnly())
            or (isinstance(watched, QLineEdit) and bool(watched.text()))
        )
        if not isinstance(watched, QAbstractSlider) and not editing:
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


MOVER = WindowMover()


class Dialog(QDialog):
    """Janela de diálogo no visual do app."""

    def __init__(self, parent: QWidget, title: str):
        # Sem StaysOnTop, no Windows a caixa abre atrás de uma janela "sempre visível".
        flags = Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        super().__init__(parent, flags | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Fluencia")
        self.body = _card(self, 22)
        self.body.setContentsMargins(22, 20, 14, 12)
        self.body.addWidget(label(title, "title"))
        self.body.addSpacing(8)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        MOVER.watch(self)


class ConfirmDialog(Dialog):
    """Caixa de confirmação."""

    def __init__(self, parent: QWidget, title: str, text: str, accept: str, reject: str):
        super().__init__(parent, title)
        message = label(text)
        message.setMinimumWidth(360)
        self.accept_button = ActionButton(accept, strong=True)
        self.accept_button.clicked.connect(self.accept)
        self.reject_button = ActionButton(reject, "Esc")
        self.reject_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.accept_button)
        buttons.addWidget(self.reject_button)
        self.body.addWidget(message)
        self.body.addSpacing(16)
        self.body.addLayout(buttons)


class Page(QWidget):
    """Conteúdo de uma aba."""

    TITLE = ""

    shortcuts_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)

    def shortcuts(self) -> list[tuple[str, Callable[[], None], Callable[[], bool]]]:
        """Tecla, ação e a condição em que ela vale enquanto a aba está aberta."""
        return []

    def opened(self) -> None:
        """Chamado quando a aba aparece."""


class MainWindow(Panel):
    """Janela única com as abas, do mesmo tamanho em todas elas."""

    SIZE = QSize(940, 600)
    MINIMUM = QSize(780, 480)

    selected = Signal(int)

    def __init__(self, settings: QSettings, on_top: bool, pages: list[Page]):
        super().__init__(settings, "window", on_top)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.pages = pages
        self.leaving: Callable[[int], bool] = lambda _index: True  # autoriza a troca de aba
        self._shortcuts: list[tuple[QShortcut, Page, Callable[[], bool]]] = []

        self.tabs = [TabButton(page.TITLE, f"Ctrl {i}") for i, page in enumerate(pages, 1)]
        self.update_button = ActionButton("Atualizar", strong=True)
        self.update_button.hide()
        header = QHBoxLayout()
        header.setContentsMargins(10, 8, 10, 8)
        header.setSpacing(4)
        for tab in self.tabs:
            header.addWidget(tab)
        header.addStretch(1)
        header.addWidget(self.update_button)
        self._stack = QStackedWidget()
        for page in pages:
            self._stack.addWidget(page)
        self.body.addLayout(header)
        self.body.addWidget(separator())
        self.body.addWidget(self._stack, 1)

        for i, tab in enumerate(self.tabs):
            tab.clicked.connect(lambda _checked, i=i: self.select(i))
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda i=i: self.select(i))
        for page in pages:
            for keys, action, condition in page.shortcuts():
                shortcut = QShortcut(QKeySequence(keys), self, activated=action)
                self._shortcuts.append((shortcut, page, condition))
            page.shortcuts_changed.connect(self._refresh_shortcuts)
        self._open(settings.value("tab", 0, int) if len(pages) > settings.value("tab", 0, int) else 0)
        self.setMinimumSize(self.MINIMUM.grownBy(self._margins()))
        self.place(self._saved_size(), 0.3)
        self._keep_on_screen()

    @property
    def index(self) -> int:
        return self._stack.currentIndex()

    @property
    def page(self) -> Page:
        return self.pages[self.index]

    def select(self, index: int) -> bool:
        """Troca de aba, se quem está aberto permitir."""
        if index != self.index:
            if not self.leaving(index):
                self._mark_tab()
                return False
            self._open(index)
        self._mark_tab()
        self.page.opened()
        return True

    def _open(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        self._settings.setValue("tab", index)
        self._mark_tab()
        self._refresh_shortcuts()
        self.setFocus()
        self.selected.emit(index)

    def _mark_tab(self) -> None:
        for i, tab in enumerate(self.tabs):
            tab.setChecked(i == self.index)

    def _refresh_shortcuts(self) -> None:
        for shortcut, page, condition in self._shortcuts:
            shortcut.setEnabled(page is self.page and condition())

    def _saved_size(self) -> QSize:
        size = self._settings.value("size")
        if isinstance(size, QSize):
            return size
        # Até a versão 1.3.26, cada aba guardava o próprio tamanho: vale o maior.
        size = self.SIZE
        for i in range(len(self.pages)):
            if isinstance(old := self._settings.value(f"size_{i}"), QSize):
                size = size.expandedTo(old)
        return size

    def _keep_on_screen(self) -> None:
        """Mantém a janela dentro da tela, mesmo que ela tenha sido guardada em outra maior."""
        screen = QApplication.screenAt(self.geometry().center()) or self.screen()
        area = screen.availableGeometry().marginsAdded(self._margins())
        self.resize(self.size().boundedTo(area.size()))
        x = max(area.left(), min(self.x(), area.right() + 1 - self.width()))
        y = max(area.top(), min(self.y(), area.bottom() + 1 - self.height()))
        self.move(x, y)

    def save_geometry(self) -> None:
        super().save_geometry()
        self._settings.setValue("size", self.card_size())
