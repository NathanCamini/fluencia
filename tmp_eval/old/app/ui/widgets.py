from datetime import date, datetime, timedelta

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QWidget,
)

from .theme import ACCENT, IDLE, MUTED, SOFT, TEXT

MONTHS = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro"
).split()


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


def friendly_date(value: str) -> str:
    when = datetime.fromisoformat(value)
    if when.date() == date.today():
        return f"hoje às {when:%H:%M}"
    if when.date() == date.today() - timedelta(days=1):
        return f"ontem às {when:%H:%M}"
    year = "" if when.year == date.today().year else f" de {when.year}"
    return f"{when.day} de {MONTHS[when.month - 1]}{year}"


class ItemDelegate(QStyledItemDelegate):
    """Item de lista com título, subtítulo e, se houver, uma barra de progresso."""

    SUBTITLE = Qt.ItemDataRole.UserRole + 1
    PROGRESS = Qt.ItemDataRole.UserRole + 2  # de 0 a 1
    CHECKED = Qt.ItemDataRole.UserRole + 3  # mostra uma caixa de seleção

    def sizeHint(self, _option, index) -> QSize:
        return QSize(0, 58 if index.data(self.PROGRESS) is None else 68)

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
        checked = index.data(self.CHECKED)
        if checked is not None:
            box = QRect(area.left() + 12, area.top() + 20, 16, 16)
            painter.setPen(QPen(QColor(ACCENT if checked else MUTED), 1.4))
            painter.setBrush(QColor(ACCENT) if checked else Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, 4, 4)
            if checked:
                painter.setPen(QPen(QColor("#202020"), 2))
                painter.drawPolyline([box.topLeft() + QPoint(*p) for p in ((4, 8), (7, 11), (12, 5))])
            area.setLeft(area.left() + 28)
        for pixels, color, top, text in (
            (14, MUTED if checked is False else TEXT, 8, index.data()),
            (12, SOFT if selected else MUTED, 30, index.data(self.SUBTITLE)),
        ):
            font.setPixelSize(pixels)
            painter.setFont(font)
            painter.setPen(QColor(color))
            line = QRect(area.left() + 12, area.top() + top, area.width() - 24, 20)
            fitted = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, line.width())
            painter.drawText(line, Qt.AlignmentFlag.AlignVCenter, fitted)
        progress = index.data(self.PROGRESS)
        if progress is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            track = QRect(area.left() + 12, area.top() + 55, area.width() - 24, 3)
            painter.setBrush(QColor(255, 255, 255, 30))
            painter.drawRoundedRect(track, 1.5, 1.5)
            track.setWidth(round(track.width() * progress))
            if track.width():
                painter.setBrush(QColor(ACCENT))
                painter.drawRoundedRect(track, 1.5, 1.5)
        painter.restore()


class TabButton(QPushButton):
    """Aba do topo da janela."""

    def __init__(self, text: str, key: str):
        super().__init__(text)
        self.setCheckable(True)
        self.setToolTip(key)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(text)

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:
        return QSize(QFontMetrics(self._font()).horizontalAdvance(self.text()) + 24, 30)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked() or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 30 if self.isChecked() else 14))
            painter.drawRoundedRect(self.rect(), 7, 7)
        if self.hasFocus():
            painter.setPen(QColor(ACCENT))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        painter.setFont(self._font())
        painter.setPen(QColor(TEXT if self.isChecked() else MUTED))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
