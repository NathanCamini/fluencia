import time

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ...cards.controller import CardsController
from ...cards.markup import to_html
from ...cards.srs import Kind, Rating, describe_delay
from ..theme import ACCENT, LEARNING, MUTED, NEW, REVIEW, SOFT, TEXT
from ..widgets import ActionButton, ElidedLabel, separator
from ..window import Dialog
from .fields import CardFields, open_menu

RATINGS = (
    (Rating.AGAIN, "Errei", "#ff8a80"),
    (Rating.HARD, "Difícil", "#e0a84a"),
    (Rating.GOOD, "Bom", "#6fcf97"),
    (Rating.EASY, "Fácil", "#6ea4ff"),
)


class RatingButton(QPushButton):
    """Resposta, com a tecla e quando o cartão volta."""

    def __init__(self, text: str, key: str, color: str):
        super().__init__(text)
        self._key, self._color = key, QColor(color)
        self.delay = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def show_delay(self, delay: str) -> None:
        self.delay = delay
        self.setAccessibleName(f"{self.text()}, volta em {delay}")
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(120, 54)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(ACCENT) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 40 if self.isDown() else 28 if self.underMouse() else 16))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
        font = QFont(self.font())
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(self._color)
        painter.drawText(QRect(0, 8, self.width(), 20), Qt.AlignmentFlag.AlignCenter, self.text())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(SOFT))
        painter.drawText(QRect(0, 28, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.delay)
        painter.setPen(QColor(MUTED))
        painter.drawText(self.rect().adjusted(0, 7, -9, 0), Qt.AlignmentFlag.AlignRight, self._key)


class EditDialog(Dialog):
    """Edição rápida do cartão que está na tela."""

    def __init__(self, parent: QWidget, cards: CardsController, card):
        super().__init__(parent, "Editar cartão")
        self.fields = CardFields(cards)
        self.fields.load(cards.store.note(card["note_id"]), card["deck"])
        self.fields.setMinimumSize(540, 340)
        save = ActionButton("Salvar", "Ctrl Enter", strong=True)
        save.setAutoDefault(False)
        save.setShortcut("Ctrl+Return")
        save.clicked.connect(self.accept)
        cancel = ActionButton("Cancelar", "Esc")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.fields.edited.connect(lambda: save.setEnabled(bool(self.fields.front.toPlainText().strip())))
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        self.body.addWidget(self.fields, 1)
        self.body.addSpacing(10)
        self.body.addLayout(buttons)
        self.fields.front.setFocus()


class StudyView(QWidget):
    """Um cartão por vez: frente, verso e a resposta."""

    closed = Signal()
    state_changed = Signal()

    def __init__(self, cards: CardsController):
        super().__init__()
        self._cards, self._store = cards, cards.store
        self._deck_id = 0
        self.card = None
        self.revealed = False
        self._shown_at = 0.0

        back = ActionButton("Baralhos", "Esc")
        back.clicked.connect(self.closed)
        self._title = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._counts = QLabel()
        self._counts.setTextFormat(Qt.TextFormat.RichText)
        header = QHBoxLayout()
        header.setContentsMargins(10, 8, 22, 0)
        header.setSpacing(4)
        header.addWidget(back)
        header.addSpacing(8)
        header.addWidget(self._title, 1)
        header.addWidget(self._counts)

        self._front, self._back = QLabel(), QLabel()
        for face in (self._front, self._back):
            face.setObjectName("face")
            face.setTextFormat(Qt.TextFormat.RichText)
            face.setWordWrap(True)
            face.setAlignment(Qt.AlignmentFlag.AlignCenter)
            face.setMaximumWidth(660)
        self._line = separator()
        stage = QWidget()
        stage.setObjectName("stage")
        content = QVBoxLayout(stage)
        content.setContentsMargins(30, 20, 30, 20)
        content.setSpacing(18)
        content.addStretch(1)
        for widget in (self._front, self._line, self._back):
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(widget, 20)
            row.addStretch(1)
            content.addLayout(row)
        content.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(stage)

        self._show = ActionButton("Mostrar resposta", "Espaço", strong=True)
        self._show.clicked.connect(self.advance)
        self.buttons = {}
        answers = QHBoxLayout()
        answers.setContentsMargins(22, 10, 22, 0)
        answers.setSpacing(8)
        for number, (rating, name, color) in enumerate(RATINGS, 1):
            button = RatingButton(name, str(number), color)
            button.clicked.connect(lambda _checked, rating=rating: self.answer(rating))
            self.buttons[rating] = button
            answers.addWidget(button, 1)
        self._answers = QWidget()
        self._answers.setLayout(answers)

        self._status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._undo = ActionButton("Desfazer", "Ctrl Z")
        self._undo.clicked.connect(self.undo)
        self._edit = ActionButton("Editar", "E")
        self._edit.clicked.connect(self.edit)
        self._more = ActionButton("Mais ▾")
        self._more.clicked.connect(self._open_menu)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 8, 10, 8)
        footer.setSpacing(4)
        footer.addWidget(self._status, 1)
        for button in (self._undo, self._edit, self._more, self._show):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self._scroll, 1)
        layout.addWidget(separator())
        layout.addWidget(self._answers)
        layout.addLayout(footer)

    def begin(self, deck_id: int) -> None:
        self._deck_id = deck_id
        self._title.show_text(self._store.deck(deck_id)["name"], MUTED)
        self._status.show_text("")
        self._next()

    def _next(self, card_id: int | None = None) -> None:
        self.card = self._store.card(card_id) if card_id else self._store.next_card(self._deck_id)
        self.revealed = False
        self._shown_at = time.monotonic()
        self._scroll.verticalScrollBar().setValue(0)
        self._render()

    def _render(self) -> None:
        card, counts = self.card, self._store.counts(self._deck_id)
        current = None if card is None else min(card["kind"], Kind.LEARNING) if card["kind"] != Kind.REVIEW else 2
        numbers = ((counts.new, NEW), (counts.learning, LEARNING), (counts.review, REVIEW))
        self._counts.setText(
            "&nbsp;&nbsp;".join(
                f'<span style="color:{color}">{f"<u>{n}</u>" if i == current else n}</span>'
                for i, (n, color) in enumerate(numbers)
            )
        )
        self._show.setVisible(card is not None and not self.revealed)
        self._answers.setVisible(card is not None and self.revealed)
        for button in (self._edit, self._more):
            button.setVisible(card is not None)
        self._undo.setVisible(self._store.can_undo)
        self._line.setVisible(self.revealed)
        self._back.setVisible(self.revealed)
        if card is None:
            self._front.setText(
                f'Pronto por hoje.<div style="font-size:14px; color:{SOFT}">{self._closing(counts)}</div>'
            )
        else:
            front, back = (card["back"], card["front"]) if card["side"] else (card["front"], card["back"])
            self._front.setText(_face(front))
            self._back.setText(_face(back) or f'<span style="color:{MUTED}">(sem verso)</span>')
            if self.revealed:
                for rating, outcome in self._store.outcomes(card).items():
                    self.buttons[rating].show_delay(describe_delay(outcome.delay))
        self.state_changed.emit()

    @staticmethod
    def _closing(counts) -> str:
        if counts.learning:
            return "Ainda há cartões em aprendizagem, que voltam mais tarde hoje."
        return "Os próximos cartões aparecem quando chegar a hora de revisar."

    # ---------- respostas ----------

    def advance(self) -> None:
        """Espaço: mostra a resposta e, com ela à vista, responde Bom."""
        if self.card is None:
            return
        if self.revealed:
            self.answer(Rating.GOOD)
            return
        self.revealed = True
        self._render()

    def answer(self, rating: Rating) -> None:
        if self.card is None or not self.revealed:
            return
        leech = self._store.answer(self.card, rating, time.monotonic() - self._shown_at)
        self._status.show_text("Cartão marcado como difícil: vale reescrevê-lo." if leech else "", TEXT)
        self._next()

    def undo(self) -> None:
        if card_id := self._store.undo():
            self._status.show_text("Desfeito.", SOFT)
            self._next(card_id)

    def edit(self) -> None:
        if self.card is None:
            return
        dialog = EditDialog(self.window(), self._cards, self.card)
        if dialog.exec():
            fields, card = dialog.fields, self.card
            self._store.update_note(
                card["note_id"], fields.front.toPlainText(), fields.back.toPlainText(), fields.tag_list, fields.kind
            )
            if fields.deck.name != card["deck"]:
                self._store.move_note(card["note_id"], self._store.deck_named(fields.deck.name))
            self.card = self._store.card(card["id"])
            if self.card is None:  # o lado invertido foi removido
                self._next()
            self._render()

    def _open_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Deixar para amanhã\t-", self.bury)
        menu.addAction("Suspender\t@", self.suspend)
        menu.addAction("Excluir cartão", self._delete)
        open_menu(self._more, menu)

    def bury(self) -> None:
        if self.card is not None:
            self._store.bury(self.card)
            self._status.show_text("Cartão deixado para amanhã.", SOFT)
            self._next()

    def suspend(self) -> None:
        if self.card is not None:
            self._store.suspend(self.card)
            self._status.show_text("Cartão suspenso. Para reativar, use Ver cartões.", SOFT)
            self._next()

    def _delete(self) -> None:
        self._store.delete_notes([self.card["id"]])
        self._status.show_text("Cartão excluído.", SOFT)
        self._next()


def _face(text: str) -> str:
    """Frente ou verso, com o texto longo em letra menor."""
    size = 24 if len(text) < 80 else 19 if len(text) < 260 else 16
    marked = to_html(text).replace("<s>", f'<s style="color:{MUTED}">')
    return f'<div style="font-size:{size}px; line-height:135%">{marked}</div>' if text.strip() else ""
