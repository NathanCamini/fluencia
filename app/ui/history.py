from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTextBrowser,
    QVBoxLayout,
)

from ..cards.controller import CardsController
from ..controller import Controller
from .cards.create import SpeechDialog
from .theme import ACCENT, MUTED, SOFT
from .widgets import ActionButton, ElidedLabel, ItemDelegate, friendly_date, separator
from .window import Page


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


class HistoryPage(Page):
    """Sessões de conversa: transcrição, edição e avaliação."""

    TITLE = "Histórico"
    SIZE = QSize(940, 580)
    MINIMUM = QSize(760, 460)

    def __init__(self, controller: Controller, cards: CardsController):
        super().__init__()
        self._controller, self._cards = controller, cards
        self._drafts: dict[int, str] = {}  # avaliações em andamento
        self._errors: dict[int, str] = {}
        self._showing_transcript = False
        self._editing = False

        self._search = QLineEdit()
        self._search.setObjectName("search")
        self._search.setPlaceholderText("Buscar por tema ou idioma")
        self._search.setFixedHeight(56)
        self._search.textChanged.connect(self.reload)

        self._list = QListWidget()
        self._list.setItemDelegate(ItemDelegate(self._list))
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
        self._make_cards = ActionButton("Criar cartões")
        self._make_cards.setToolTip("Leva um trecho, a sessão inteira ou as correções para um baralho")
        self._make_cards.clicked.connect(self.create_cards)
        self._request = ActionButton("Copiar pedido")
        self._request.setToolTip("Copia o pedido de avaliação para colar em um chat de IA")
        self._request.clicked.connect(self._copy_request)
        self._cancel = ActionButton("Cancelar", "Esc")
        self._cancel.clicked.connect(self._stop_editing)
        self._save = ActionButton("Salvar", "Ctrl S", strong=True)
        self._save.clicked.connect(self._save_edit)
        self._delete = ActionButton("Excluir")
        self._delete.clicked.connect(self._delete_current)
        self._confirm = QTimer(self, singleShot=True, interval=4000)
        self._confirm.timeout.connect(lambda: self._delete.set_action("Excluir"))
        self._review = ActionButton("Avaliar", strong=True)
        self._review.clicked.connect(self._start_review)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 8, 10, 8)
        footer.setSpacing(4)
        footer.addWidget(self._status, 1)
        self._reading = (
            self._view, self._edit, self._copy, self._request, self._delete, self._make_cards, self._review,
        )  # fmt: skip
        self._writing = (self._cancel, self._save)
        for button in (*self._reading, *self._writing):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._search)
        layout.addWidget(separator())
        layout.addLayout(middle, 1)
        layout.addWidget(separator())
        layout.addLayout(footer)

        controller.history_changed.connect(self.reload)
        controller.review_delta.connect(self._on_delta)
        controller.review_done.connect(self._on_done)

    def shortcuts(self):
        return [("Ctrl+S", self._save_edit, lambda: True), ("Escape", self._escape, lambda: True)]

    def opened(self) -> None:
        self.reload()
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
                ItemDelegate.SUBTITLE,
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
        for button in (self._view, self._copy, self._request, self._make_cards):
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

    def create_cards(self) -> None:
        session_id = self._current_id()
        if session_id is None:
            return
        db = self._controller.db
        row = db.session(session_id)
        message = SpeechDialog.ask(
            self.window(), self._cards, row["language_name"], db.transcript(session_id), row["feedback"] or ""
        )
        if message:
            self._status.show_text(message)

    def _copy_request(self) -> None:
        session_id = self._current_id()
        if session_id is not None:
            QApplication.clipboard().setText(self._controller.review_request(session_id))
            self._request.set_action("Copiado")

    @property
    def editing(self) -> bool:
        return self._editing

    def _escape(self) -> None:
        self._stop_editing() if self._editing else self.window().hide()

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
