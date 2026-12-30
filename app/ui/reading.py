import html
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..cards.controller import CardsController
from ..languages import LANGUAGES, language_name
from ..reading.controller import Mark, ReadingController
from ..reading.pdf import PdfError, page_count
from ..reading.segment import Token
from .cards.create import CardDialog, Draft
from .pages import PagesDialog
from .theme import KIND_COLOR, KIND_LABEL, MUTED, SOFT, TEXT
from .widgets import ActionButton, ElidedLabel, ItemDelegate, TabButton, label, separator
from .window import Page


class SentenceView(QWidget):
    """A frase aberta, com uma linha pontilhada sob cada expressão. Clicar abre a explicação."""

    picked = Signal(object)  # Mark ou None
    selected = Signal()  # outra frase do parágrafo
    menu_requested = Signal(QPoint)

    WIDEST = 660
    LEADING = 1.5

    def __init__(self):
        super().__init__()
        self._text = ""
        self._tokens: list[Token] = []
        self._marks: list[Mark] = []
        self._active: Mark | None = None
        self._spans: list[tuple[int, int]] = []
        self.sentence: int | None = None  # frase escolhida, quando há várias
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMouseTracking(True)

    def show_sentence(self, text: str, tokens: list[Token], spans: list[tuple[int, int]]) -> None:
        self._text, self._tokens, self._marks, self._active = text, tokens, [], None
        self._spans, self.sentence = spans, None
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def show_marks(self, marks: list[Mark], active: Mark | None) -> None:
        self._marks, self._active = marks, active
        self.update()

    def _layout(self, width: int) -> QTextLayout:
        length = len(self._text)
        font = QFont(self.font())
        font.setPixelSize(30 if length < 60 else 25 if length < 140 else 21 if length < 260 else 18)
        layout = QTextLayout(self._text, font)
        option = QTextOption(Qt.AlignmentFlag.AlignHCenter)
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        y = 0.0
        usable = min(width, self.WIDEST)
        while (line := layout.createLine()).isValid():
            line.setLineWidth(usable)
            line.setPosition(QPointF((width - usable) / 2, y))
            y += line.height() * self.LEADING
        layout.endLayout()
        return layout

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        layout = self._layout(width)
        last = layout.lineAt(layout.lineCount() - 1)
        return round(last.y() + last.height() * self.LEADING) + 6 if layout.lineCount() else 40

    def sizeHint(self) -> QSize:
        return QSize(self.WIDEST, self.heightForWidth(self.WIDEST))

    def _covering(self, index: int) -> list[Mark]:
        return [mark for mark in self._marks if index in mark.words]

    def _levels(self) -> list[int]:
        """Altura da linha de cada expressão: as que dividem palavras ficam uma sob a outra."""
        levels: list[int] = []
        for i, mark in enumerate(self._marks):
            shared = [k for k in range(i) if set(self._marks[k].words) & set(mark.words)]
            taken = {levels[k] for k in shared}
            levels.append(next(level for level in range(i + 1) if level not in taken))
        return [min(level, 2) for level in levels]

    def _segments(self, mark: Mark) -> list[tuple[int, int]]:
        """Trechos da frase sob a linha; ela segue contínua entre palavras vizinhas."""
        segments: list[list[int]] = []
        for i, index in enumerate(mark.words):
            token = self._tokens[index]
            if i and mark.words[i - 1] == index - 1:
                segments[-1][1] = token.end
            else:
                segments.append([token.start, token.end])
        return [(start, end) for start, end in segments]

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        layout = self._layout(self.width())
        if self.sentence is not None:
            self._draw_selection(painter, layout, *self._spans[self.sentence])
        for mark, level in zip(self._marks, self._levels()):
            color = QColor(KIND_COLOR[mark.kind])
            for start, end in self._segments(mark):
                self._draw_segment(painter, layout, start, end, color, level, mark is self._active)
        painter.setPen(QColor(TEXT))
        layout.draw(painter, QPointF(0, 0))

    def _draw_selection(self, painter, layout, start: int, end: int) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 22))
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            first, last = max(start, line.textStart()), min(end, line.textStart() + line.textLength())
            if first < last:
                left, right = line.cursorToX(first)[0], line.cursorToX(last)[0]
                painter.drawRoundedRect(QRectF(left - 4, line.y() - 2, right - left + 8, line.height() + 4), 5, 5)

    def _draw_segment(self, painter, layout, start: int, end: int, color: QColor, level: int, active: bool) -> None:
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            first = max(start, line.textStart())
            last = min(end, line.textStart() + line.textLength())
            last -= len(self._text[first:last]) - len(self._text[first:last].rstrip())
            if first >= last:
                continue
            left, right = line.cursorToX(first)[0], line.cursorToX(last)[0]
            if active:
                background = QColor(color)
                background.setAlpha(46)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(background)
                painter.drawRoundedRect(QRectF(left - 3, line.y(), right - left + 6, line.height()), 4, 4)
            pen = QPen(color, 2.4, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.RoundCap)
            pen.setDashPattern([0.01, 2.1])
            painter.setPen(pen)
            y = line.y() + line.height() + 1 + 4 * level
            painter.drawLine(QPointF(left + 1, y), QPointF(right - 1, y))

    def _marks_at(self, position: QPointF) -> list[Mark]:
        layout = self._layout(self.width())
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            if not line.y() <= position.y() < line.y() + line.height() * self.LEADING:
                continue
            for index, token in enumerate(self._tokens):
                if line.textStart() <= token.start < line.textStart() + line.textLength():
                    left, right = line.cursorToX(token.start)[0], line.cursorToX(token.end)[0]
                    if left <= position.x() <= right:
                        return self._covering(index)
        return []

    def _select_at(self, position: QPointF, toggle: bool) -> None:
        """Escolhe a frase sob o mouse; clicar de novo desfaz."""
        if len(self._spans) < 2:
            return
        layout = self._layout(self.width())
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            if line.y() <= position.y() < line.y() + line.height() * self.LEADING:
                cursor = line.xToCursor(position.x())
                index = next((i for i, (_, end) in enumerate(self._spans) if cursor <= end), None)
                self.sentence = None if toggle and index == self.sentence else index
                self.selected.emit()
                self.update()
                return

    def contextMenuEvent(self, event) -> None:
        self._select_at(QPointF(event.pos()), toggle=False)
        self.menu_requested.emit(event.globalPos())

    def mouseMoveEvent(self, event) -> None:
        marks = self._marks_at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if marks else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self.rect().contains(event.position().toPoint()):
            return  # a janela foi arrastada
        marks = self._marks_at(event.position())
        if marks:  # cliques seguidos percorrem as expressões sobrepostas
            following = marks.index(self._active) + 1 if self._active in marks else 0
            self.picked.emit(marks[following] if following < len(marks) else None)
        else:
            self._select_at(event.position(), toggle=True)


class LibraryView(QWidget):
    """Livros importados, com progresso de leitura e de tradução."""

    opened = Signal(int)

    def __init__(self, controller: ReadingController):
        super().__init__()
        self._controller = controller
        self._list = QListWidget()
        self._list.setItemDelegate(ItemDelegate(self._list))
        self._list.setMouseTracking(True)
        self._list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.currentItemChanged.connect(lambda *_: self._show_current())
        self._list.itemDoubleClicked.connect(lambda _: self.open_current())
        self._empty = label("Arraste um livro em PDF para cá ou clique em Adicionar PDF.", "hint")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content = QVBoxLayout()
        content.setContentsMargins(10, 10, 10, 10)
        content.addWidget(self._list, 1)
        content.addWidget(self._empty, 1)

        self._status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._code = ""  # idioma do próximo livro; vazio detecta pelo texto
        self._language = ActionButton("")
        self._language.setToolTip("Idioma do próximo livro adicionado")
        self._language.clicked.connect(self._choose_language)
        self._set_language("")
        self._add = ActionButton("Adicionar PDF", "Ctrl O")
        self._add.clicked.connect(self.choose_file)
        self._delete = ActionButton("Excluir")
        self._delete.clicked.connect(self._delete_current)
        self._confirm = QTimer(self, singleShot=True, interval=4000)
        self._confirm.timeout.connect(lambda: self._delete.set_action("Excluir"))
        self._translate = ActionButton("Traduzir")
        self._translate.clicked.connect(self._toggle_translation)
        self._read = ActionButton("Ler", "Enter", strong=True)
        self._read.clicked.connect(self.open_current)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 8, 10, 8)
        footer.setSpacing(4)
        footer.addWidget(self._status, 1)
        footer.addWidget(self._language)
        for button in (self._add, self._delete, self._translate, self._read):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(content, 1)
        layout.addWidget(separator())
        layout.addLayout(footer)

        controller.library_changed.connect(self._refresh_if_visible)
        controller.import_status.connect(self._status.show_text)
        controller.imported.connect(self._on_imported)
        self._books: dict[int, object] = {}
        self.reload()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self.reload()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.reload()

    def reload(self, select: int | None = None) -> None:
        select = select or self._current_id()
        self._books = {book["id"]: book for book in self._controller.books()}
        listed = [self._list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self._list.count())]
        self._list.blockSignals(True)
        if listed != list(self._books):
            self._list.clear()
            for book_id in self._books:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, book_id)
                self._list.addItem(item)
        for row, book in enumerate(self._books.values()):
            item = self._list.item(row)
            read = book["read"] / max(1, book["total"] - 1)
            item.setText(book["title"])
            item.setData(ItemDelegate.SUBTITLE, self._describe(book, read))
            item.setData(ItemDelegate.PROGRESS, min(1.0, read))
            if book["id"] == select:
                self._list.setCurrentItem(item)
        if self._list.currentItem() is None and self._books:
            self._list.setCurrentRow(0)
        self._list.blockSignals(False)
        self._list.setVisible(bool(self._books))
        self._empty.setVisible(not self._books)
        self._show_current()

    def _describe(self, book, read: float) -> str:
        parts = [language_name(book["language_code"]).capitalize(), f"{min(1.0, read):.0%} lido"]
        done = book["translated"] / book["total"]
        if done == 1:
            parts.append("traduzido")
        elif book["translating"]:
            parts.append(f"traduzindo: {int(done * 100)}%")
            if self._controller.translator_message:
                parts.append(self._controller.translator_message)
            elif seconds := self._controller.remaining(book):
                parts.append(f"cerca de {_duration(seconds)} restantes")
        elif done:
            parts.append(f"tradução pausada em {int(done * 100)}%")
        return ", ".join(parts)

    def _current_id(self) -> int | None:
        item = self._list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show_current(self) -> None:
        book = self._books.get(self._current_id())
        for button in (self._delete, self._read):
            button.setVisible(book is not None)
        self._read.set_action("Continuar" if book and book["read"] else "Ler", "Enter")
        improvable = book is not None and self._controller.can_improve(book)
        self._translate.setVisible(book is not None and (improvable or book["translated"] < book["total"]))
        self._translate.set_action(
            "Traduzir de novo"
            if improvable
            else "Pausar tradução"
            if book and book["translating"]
            else "Traduzir livro"
        )
        self._translate.setToolTip("Refaz a tradução com a IA configurada hoje" if improvable else "")
        if not self._confirm.isActive():
            self._delete.set_action("Excluir")
        self._add.setEnabled(not self._controller.importing)

    def _choose_language(self) -> None:
        menu = QMenu(self)
        for code in ("", *LANGUAGES):
            action = menu.addAction(language_name(code).capitalize() if code else "Detectar pelo texto")
            action.setCheckable(True)
            action.setChecked(code == self._code)
            action.triggered.connect(lambda _checked, code=code: self._set_language(code))
        menu.exec(self._language.mapToGlobal(self._language.rect().topLeft()) - QPoint(0, menu.sizeHint().height()))

    def _set_language(self, code: str) -> None:
        self._code = code
        self._language.set_action(f"Idioma: {language_name(code) if code else 'detectar'} ▾")

    def choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Escolher livro", "", "PDF (*.pdf)")
        if path:
            self.import_file(Path(path))

    def import_file(self, path: Path) -> None:
        """Mostra as páginas do PDF e importa as que a pessoa deixar."""
        if self._controller.importing:
            return
        try:
            dialog = PagesDialog(self.window(), path, page_count(path))
        except PdfError as exc:
            self._on_imported(0, str(exc))
            return
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._controller.import_pdf(path, self._code, dialog.skipped)
            self._add.setEnabled(False)

    def _on_imported(self, book_id: int, error: str) -> None:
        self.reload(book_id or None)
        self._status.show_text(error or "Livro adicionado.", TEXT if error else SOFT)

    def open_current(self) -> None:
        book_id = self._current_id()
        if book_id is not None:
            self.opened.emit(book_id)

    def _toggle_translation(self) -> None:
        book = self._books.get(self._current_id())
        if book is not None and self._controller.can_improve(book):
            self._controller.improve(book["id"])
        elif book is not None:
            self._controller.set_translating(book["id"], not book["translating"])

    def _delete_current(self) -> None:
        book_id = self._current_id()
        if book_id is None:
            return
        if not self._confirm.isActive():  # o segundo clique confirma
            self._delete.set_action("Excluir de vez?")
            self._confirm.start()
            return
        self._confirm.stop()
        self._controller.delete(book_id)


class ReaderView(QWidget):
    """Uma frase ou um parágrafo por vez, com tradução e dicas sob demanda."""

    closed = Signal()

    def __init__(self, controller: ReadingController, cards: CardsController):
        super().__init__()
        self._controller, self._cards = controller, cards
        self._notice = ""  # aviso até a próxima frase
        self._active: Mark | None = None
        self._show_translation = False
        self._show_tips = False

        back = ActionButton("Biblioteca", "Esc")
        back.clicked.connect(self.closed.emit)
        self._title = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._by_sentence = TabButton("Frase", "Uma frase por vez")
        self._by_sentence.clicked.connect(lambda: self._set_mode(False))
        self._by_paragraph = TabButton("Parágrafo", "Um parágrafo por vez")
        self._by_paragraph.clicked.connect(lambda: self._set_mode(True))
        header = QHBoxLayout()
        header.setContentsMargins(10, 8, 10, 0)
        header.setSpacing(4)
        header.addWidget(back)
        header.addSpacing(8)
        header.addWidget(self._title, 1)
        header.addWidget(self._by_sentence)
        header.addWidget(self._by_paragraph)

        self._sentence = SentenceView()
        self._sentence.picked.connect(self._pick)
        self._sentence.menu_requested.connect(self._open_menu)
        self._card = QLabel()
        self._translation = label(name="translation")
        self._tips = QLabel()
        for widget in (self._card, self._tips):
            widget.setObjectName("card")
            widget.setTextFormat(Qt.TextFormat.RichText)
        for widget in (self._card, self._translation, self._tips):
            widget.setWordWrap(True)
            widget.setMaximumWidth(SentenceView.WIDEST)
            widget.hide()
        self._translation.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        stage = QWidget()
        stage.setObjectName("stage")
        column = QVBoxLayout(stage)
        column.setContentsMargins(28, 20, 28, 20)
        column.setSpacing(18)
        column.addStretch(1)
        column.addWidget(self._sentence)
        for widget in (self._card, self._translation, self._tips):
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(widget, 100)
            row.addStretch(1)
            column.addLayout(row)
        column.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidget(stage)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setAutoFillBackground(False)

        self._previous = ActionButton("Anterior", "←")
        self._previous.clicked.connect(lambda: controller.step(-1))
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setAccessibleName("Posição no livro")
        self._slider.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._slider.valueChanged.connect(controller.go)
        self._next = ActionButton("Próxima", "→")
        self._next.clicked.connect(lambda: controller.step(1))
        navigation = QHBoxLayout()
        navigation.setContentsMargins(10, 8, 10, 0)
        navigation.setSpacing(10)
        navigation.addWidget(self._previous)
        navigation.addWidget(self._slider, 1)
        navigation.addWidget(self._next)

        self._status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._position = label(name="hint")
        self._position.setWordWrap(False)
        self._tips_button = ActionButton("Dicas", "D")
        self._tips_button.clicked.connect(self.toggle_tips)
        self._card_button = ActionButton("Adicionar ao baralho", "A")
        self._card_button.setToolTip("Cria um cartão com a frase; no parágrafo, clique antes na frase desejada")
        self._card_button.clicked.connect(self.create_card)
        self._translation_button = ActionButton("Ver tradução", "T", strong=True)
        self._translation_button.clicked.connect(self.toggle_translation)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 4, 10, 8)
        footer.setSpacing(6)
        footer.addWidget(self._position)
        footer.addSpacing(8)
        footer.addWidget(self._status, 1)
        footer.addWidget(self._card_button)
        footer.addWidget(self._tips_button)
        footer.addWidget(self._translation_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self._scroll, 1)
        layout.addWidget(separator())
        layout.addLayout(navigation)
        layout.addLayout(footer)

        controller.unit_changed.connect(self._on_unit)
        controller.content_changed.connect(self._render)

    def _set_mode(self, by_paragraph: bool) -> None:
        self._controller.set_by_paragraph(by_paragraph)
        self._mark_mode()

    def _mark_mode(self) -> None:
        self._by_sentence.setChecked(not self._controller.by_paragraph)
        self._by_paragraph.setChecked(self._controller.by_paragraph)

    def toggle_translation(self) -> None:
        self._show_translation = not self._show_translation
        self._render()

    def toggle_tips(self) -> None:
        self._show_tips = not self._show_tips
        self._render()

    def _open_menu(self, position: QPoint) -> None:
        menu = QMenu(self)
        menu.addAction("Adicionar ao baralho\tA", self.create_card)
        menu.exec(position)

    def create_card(self) -> None:
        """Abre o cartão já preenchido com a frase, a tradução, as notas e as expressões."""
        controller, chosen = self._controller, self._sentence.sentence
        unit = controller.unit if chosen is None else [controller.unit[chosen]]
        start, end = controller.spans[chosen] if chosen is not None else (0, len(controller.text))
        text = controller.text[start:end]
        translation = " ".join(s.translation for s in unit) if all(s.translation for s in unit) else ""
        marks = [
            mark for mark in controller.marks() if all(start <= controller.tokens[i].start < end for i in mark.words)
        ]
        variants = [Draft("Tradução", text, translation)]
        notes = [f"**{mark.text}**: {mark.meaning}" for mark in marks]
        if chosen is None and controller.analysis:
            notes += controller.analysis["tips"]
        if notes and translation:
            variants.append(Draft("Tradução e notas", text, "\n\n".join([translation, *notes])))
        if self._active in marks:  # a expressão aberta aparece primeiro
            marks.sort(key=lambda mark: mark is not self._active)
        marks = marks[:3]
        for mark in marks:
            name = mark.text if len(mark.text) <= 24 else f"{mark.text[:23]}…"
            variants.append(Draft(name, mark.text, f"{mark.meaning}\n\n{text}"))
        dialog = CardDialog(
            self.window(), self._cards, language_name(controller.book["language_code"]), variants, "leitura"
        )
        if self._active in marks:
            dialog.select(len(variants) - len(marks))
        if dialog.exec():
            self._notice = dialog.message
            self._render()

    def escape(self) -> None:
        if self._active is not None:
            self._pick(None)
        else:
            self.closed.emit()

    def _pick(self, mark: Mark | None) -> None:
        self._active = mark
        self._render()

    def _on_unit(self) -> None:
        controller = self._controller
        if controller.book is None:
            return
        self._active, self._show_translation, self._show_tips = None, False, False
        self._notice = ""
        self._title.show_text(controller.book["title"], MUTED)
        self._sentence.show_sentence(controller.text, controller.tokens, controller.spans)
        self._slider.blockSignals(True)
        self._slider.setRange(0, controller.count - 1)
        self._slider.setPageStep(max(1, controller.count // 20))
        self._slider.setValue(controller.index)
        self._slider.blockSignals(False)
        share = controller.index / max(1, controller.count - 1)
        self._position.setText(f"{controller.index + 1} de {controller.count}  ·  {share:.0%}")
        self._previous.setEnabled(controller.index > 0)
        self._next.setEnabled(controller.index < controller.count - 1)
        self._mark_mode()
        self._scroll.verticalScrollBar().setValue(0)
        self._render()

    def _render(self) -> None:
        controller = self._controller
        if controller.book is None:
            return
        marks = controller.marks()
        if self._active not in marks:
            self._active = None
        self._sentence.show_marks(marks, self._active)
        self._card.setVisible(self._active is not None)
        if self._active is not None:
            self._card.setText(_mark_html(self._active))

        translation, analysis = controller.translation, controller.analysis
        self._translation_button.set_action("Ocultar tradução" if self._show_translation else "Ver tradução", "T")
        self._translation.setVisible(self._show_translation)
        self._translation.setText(translation or "Traduzindo…")
        self._tips_button.set_action("Ocultar dicas" if self._show_tips else "Dicas", "D")
        self._tips.setVisible(self._show_tips)
        self._tips.setText(_tips_html(marks, analysis) if analysis else "Preparando as dicas…")
        self._status.show_text(self._notice or controller.message, TEXT if controller.error else SOFT)


def _duration(seconds: float) -> str:
    return f"{round(seconds / 3600)} h" if seconds >= 5400 else f"{max(1, round(seconds / 60))} min"


def _mark_html(mark: Mark) -> str:
    return (
        f'<div style="color:{KIND_COLOR[mark.kind]}; font-size:12px; font-weight:600">'
        f"{KIND_LABEL[mark.kind]}</div>"
        f'<div style="font-size:17px; margin:4px 0">{html.escape(mark.text)}</div>'
        f"<div>{html.escape(mark.meaning)}</div>"
    )


def _tips_html(marks: list[Mark], analysis: dict) -> str:
    def soft(text: str) -> str:
        return f'<span style="color:{MUTED}">{html.escape(text)}</span>'

    vocabulary = []
    for word in analysis["vocabulary"]:
        lemma = f" {soft(word['lemma'])}" if word["lemma"] and word["lemma"] != word["word"] else ""
        vocabulary.append(f"<b>{html.escape(word['word'])}</b>{lemma}: {html.escape(word['meaning'])}")
    sections = {
        "Expressões": [
            f'<b style="color:{KIND_COLOR[mark.kind]}">{html.escape(mark.text)}</b>: {html.escape(mark.meaning)}'
            for mark in marks
        ],
        "Dicas": [html.escape(tip) for tip in analysis["tips"]],
        "Em outros contextos": [
            f"{html.escape(example['text'])}<br>{soft(example['translation'])}"
            for example in analysis["examples"]
        ],
        "Vocabulário": vocabulary,
    }
    parts = []
    for title, items in sections.items():
        if items:
            top = 14 if parts else 0
            parts.append(
                f'<div style="color:{MUTED}; font-size:12px; font-weight:600; margin-top:{top}px">{title}</div>'
            )
            parts += [f'<div style="margin-top:6px">{item}</div>' for item in items]
    return "".join(parts) or "Esta frase não tem pontos de atenção."


class ReadingPage(Page):
    """Leitura: biblioteca e leitor."""

    TITLE = "Leitura"

    def __init__(self, controller: ReadingController, cards: CardsController):
        super().__init__()
        self._controller = controller
        self.setAcceptDrops(True)
        self.library = LibraryView(controller)
        self.reader = ReaderView(controller, cards)
        self._stack = QStackedWidget()
        self._stack.addWidget(self.library)
        self._stack.addWidget(self.reader)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._stack)
        self.library.opened.connect(self.open_book)
        self.reader.closed.connect(self.show_library)

    @property
    def reading(self) -> bool:
        return self._stack.currentWidget() is self.reader

    @property
    def importing(self) -> bool:
        return self._controller.importing

    def shortcuts(self):
        def reading() -> bool:
            return self.reading

        def in_library() -> bool:
            return not self.reading

        step, reader, library = self._controller.step, self.reader, self.library
        return [
            ("Right", lambda: step(1), reading),
            ("Down", lambda: step(1), reading),
            ("Left", lambda: step(-1), reading),
            ("Up", lambda: step(-1), reading),
            ("T", reader.toggle_translation, reading),
            ("Return", reader.toggle_translation, reading),
            ("D", reader.toggle_tips, reading),
            ("A", reader.create_card, reading),
            ("Escape", reader.escape, reading),
            ("Return", library.open_current, in_library),
            ("Ctrl+O", library.choose_file, in_library),
            ("Escape", lambda: self.window().hide(), in_library),
        ]

    def open_book(self, book_id: int) -> None:
        self._controller.open(book_id)
        self._stack.setCurrentWidget(self.reader)
        self.shortcuts_changed.emit()

    def show_library(self) -> None:
        self._controller.close_book()
        self._stack.setCurrentWidget(self.library)
        self.shortcuts_changed.emit()

    def dragEnterEvent(self, event) -> None:
        if self._dropped(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        path = self._dropped(event)
        if path:
            if self.reading:
                self.show_library()
            # Depois do evento: a janela de páginas prenderia o programa de onde o arquivo foi arrastado.
            QTimer.singleShot(0, lambda: self.library.import_file(path))

    @staticmethod
    def _dropped(event) -> Path | None:
        files = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        return next((path for path in files if path.suffix.lower() == ".pdf"), None)
