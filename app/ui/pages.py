import logging
import threading
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QWidget,
)

from ..reading.pdf import thumbnails
from .theme import MUTED, SOFT, TEXT
from .widgets import ActionButton, label
from .window import Dialog

log = logging.getLogger(__name__)

PAGE = QSize(132, 180)
CELL = QSize(156, 218)


class PageDelegate(QStyledItemDelegate):
    """Miniatura com o número embaixo; a página que não entra fica apagada."""

    SKIPPED = Qt.ItemDataRole.UserRole

    def sizeHint(self, _option, _index) -> QSize:
        return CELL

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cell, skipped = option.rect, index.data(self.SKIPPED)
        if option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 18))
            painter.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 8, 8)
        picture = index.data(Qt.ItemDataRole.DecorationRole)
        size = picture.deviceIndependentSize().toSize() if picture else PAGE
        area = QRect(cell.center().x() - size.width() // 2, cell.top() + 10 + PAGE.height() - size.height(), 0, 0)
        area.setSize(size)
        painter.setOpacity(0.16 if skipped else 1)
        if picture:
            painter.drawPixmap(area, picture)
        else:
            painter.fillRect(area, QColor(255, 255, 255, 20))
        painter.setOpacity(1)
        if skipped:
            middle = area.center()
            painter.setPen(QPen(QColor(TEXT), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(middle.x() - 9, middle.y() - 9, middle.x() + 9, middle.y() + 9)
            painter.drawLine(middle.x() - 9, middle.y() + 9, middle.x() + 9, middle.y() - 9)
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor(MUTED if skipped else SOFT))
        number = str(index.row() + 1)
        painter.drawText(
            QRect(cell.left(), cell.bottom() - 26, cell.width(), 20),
            Qt.AlignmentFlag.AlignCenter,
            f"{number}, fora" if skipped else number,
        )
        painter.restore()


class PagesDialog(Dialog):
    """Mostra as páginas do PDF para a pessoa tirar as que não fazem parte da leitura."""

    _rendered = Signal(int, QImage)

    def __init__(self, parent: QWidget, path: Path, total: int):
        super().__init__(parent, "Quais páginas entram na leitura?")
        hint = "Clique para tirar uma página, como a capa ou o índice. Com Shift, o clique vale para o intervalo."
        self.body.addWidget(label(hint, "hint"))
        self.body.addSpacing(8)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setItemDelegate(PageDelegate(self.list))
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setMinimumSize(5 * CELL.width() + 16, 2 * CELL.height() + 10)
        for _ in range(total):
            item = QListWidgetItem()
            item.setData(PageDelegate.SKIPPED, False)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemClicked.connect(self._on_clicked)
        self.body.addWidget(self.list, 1)

        self._count = label("", "hint")
        cancel = ActionButton("Cancelar", "Esc")
        cancel.clicked.connect(self.reject)
        self.accept_button = ActionButton("Adicionar livro", "Enter", strong=True)
        self.accept_button.clicked.connect(self.accept)
        footer = QHBoxLayout()
        footer.addWidget(self._count, 1)
        footer.addWidget(cancel)
        footer.addWidget(self.accept_button)
        self.body.addSpacing(8)
        self.body.addLayout(footer)
        for key in ("Return", "Enter"):
            QShortcut(QKeySequence(key), self, activated=self.accept_button.click)
        QShortcut(QKeySequence("Space"), self, activated=lambda: self._toggle(self.list.currentRow()))

        self._last = 0  # última página clicada, início do intervalo com Shift
        self._show_count()
        self._closed = threading.Event()
        self._rendered.connect(self._on_rendered, Qt.ConnectionType.QueuedConnection)
        self.finished.connect(lambda _result: self._closed.set())
        ratio = self.devicePixelRatioF()
        threading.Thread(target=self._render, args=(path, PAGE * ratio), daemon=True).start()

    @property
    def skipped(self) -> set[int]:
        return {i for i in range(self.list.count()) if self.list.item(i).data(PageDelegate.SKIPPED)}

    def _on_clicked(self, item: QListWidgetItem) -> None:
        shift = QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier
        self._toggle(self.list.row(item), until_last=bool(shift))

    def _toggle(self, row: int, until_last: bool = False) -> None:
        """Tira ou devolve a página; no intervalo, todas ficam como a última que foi clicada."""
        if until_last:
            skip = self.list.item(self._last).data(PageDelegate.SKIPPED)
            rows = range(min(row, self._last), max(row, self._last) + 1)
        else:
            skip, rows = not self.list.item(row).data(PageDelegate.SKIPPED), [row]
        for i in rows:
            self.list.item(i).setData(PageDelegate.SKIPPED, skip)
        self._last = row
        self._show_count()

    def _show_count(self) -> None:
        total = self.list.count()
        kept = total - len(self.skipped)
        pages = "1 página" if total == 1 else f"{total} páginas"
        self._count.setText(pages if kept == total else f"{kept} de {pages}")
        self.accept_button.setEnabled(kept > 0)

    def _render(self, path: Path, size: QSize) -> None:
        try:
            for number, width, height, stride, pixels in thumbnails(path, size.width(), size.height()):
                if self._closed.is_set():
                    return
                image = QImage(pixels, width, height, stride, QImage.Format.Format_RGB32)
                self._rendered.emit(number, image.copy())
        except Exception:  # sem miniatura, a página ainda pode ser escolhida pelo número
            log.exception("Falha ao mostrar as páginas")

    def _on_rendered(self, number: int, image: QImage) -> None:
        picture = QPixmap.fromImage(image)
        picture.setDevicePixelRatio(self.devicePixelRatioF())
        self.list.item(number).setData(Qt.ItemDataRole.DecorationRole, picture)
