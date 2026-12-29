from collections.abc import Callable

from PySide6.QtCore import QPoint, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...cards.controller import CardsController
from ...cards.notetypes import IMPORTED, field_names
from ...cards.store import split_tags
from ..widgets import ActionButton, TabButton, label
from ..window import Dialog


def open_menu(button: QPushButton, menu: QMenu, above: bool = True) -> None:
    corner = button.rect().topLeft() if above else button.rect().bottomLeft()
    menu.exec(button.mapToGlobal(corner) - QPoint(0, menu.sizeHint().height() if above else 0))


class TextDialog(Dialog):
    """Pede uma linha de texto, como o nome de um baralho."""

    def __init__(self, parent: QWidget, title: str, accept: str, text: str = "", hint: str = ""):
        super().__init__(parent, title)
        self.field = QLineEdit(text)
        self.field.setObjectName("field")
        self.field.setMinimumWidth(360)
        self.field.selectAll()
        self.body.addWidget(self.field)
        if hint:
            self.body.addSpacing(6)
            self.body.addWidget(label(hint, "hint"))
        self.accept_button = ActionButton(accept, "Enter", strong=True)
        self.accept_button.clicked.connect(self.accept)
        self.accept_button.setDefault(True)
        reject = ActionButton("Cancelar", "Esc")
        reject.setAutoDefault(False)
        reject.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.accept_button)
        buttons.addWidget(reject)
        self.body.addSpacing(14)
        self.body.addLayout(buttons)
        self.field.setFocus()

    @classmethod
    def ask(cls, *args, **options) -> str:
        """Texto digitado, ou vazio se a pessoa cancelar."""
        dialog = cls(*args, **options)
        return dialog.field.text().strip() if dialog.exec() else ""


def deck_menu(parent: QWidget, cards: CardsController, choose: Callable[[int], None]) -> QMenu:
    """Menu com os baralhos e a opção de criar um."""

    def create() -> None:
        hint = "Use :: para criar um dentro de outro, como Inglês::Viagem."
        if name := TextDialog.ask(parent.window(), "Novo baralho", "Criar", hint=hint):
            choose(cards.store.deck_named(name))
            cards.changed.emit()

    menu = QMenu(parent)
    for deck in cards.store.decks():
        menu.addAction(deck["name"].replace("&", "&&"), lambda deck_id=deck["id"]: choose(deck_id))
    menu.addSeparator()
    menu.addAction("Novo baralho…", create)
    return menu


class DeckButton(ActionButton):
    """Baralho de destino, trocado por um menu."""

    chosen = Signal()

    def __init__(self, cards: CardsController):
        super().__init__("")
        self._cards = cards
        self.name = ""
        self.setAutoDefault(False)
        self.clicked.connect(self._open)

    def set_name(self, name: str) -> None:
        self.name = name
        short = name if len(name) <= 34 else f"…{name[-33:]}"
        self.set_action(f"Baralho: {short.replace('&', '&&')} ▾")

    def _open(self) -> None:
        def choose(deck_id: int) -> None:
            self.set_name(self._cards.store.deck(deck_id)["name"])
            self.chosen.emit()

        open_menu(self, deck_menu(self, self._cards, choose))


class CardFields(QWidget):
    """Frente, verso, etiquetas, baralho e tipo, usados ao criar e ao editar."""

    edited = Signal()

    def __init__(self, cards: CardsController):
        super().__init__()
        self.front, self.back = QPlainTextEdit(), QPlainTextEdit()
        for field, name in ((self.front, "Frente"), (self.back, "Verso")):
            field.setAccessibleName(name)
            field.setTabChangesFocus(True)
            field.setMinimumHeight(64)
            field.textChanged.connect(self.edited)
        self.tags = QLineEdit()
        self.tags.setObjectName("field")
        self.tags.setAccessibleName("Etiquetas")
        self.tags.setPlaceholderText("Etiquetas, separadas por espaço")
        self.tags.textEdited.connect(lambda _: self.edited.emit())
        self.deck = DeckButton(cards)
        self.deck.chosen.connect(self.edited)
        self.reversed = TabButton("Também invertido", "Cria um segundo cartão, do verso para a frente")
        self.reversed.setAutoDefault(False)
        self.reversed.toggled.connect(lambda _: self.edited.emit())

        options = QHBoxLayout()
        options.setSpacing(4)
        options.addWidget(self.deck)
        options.addStretch(1)
        options.addWidget(self.reversed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(label("Frente", "section"))
        layout.addWidget(self.front, 2)
        layout.addWidget(label("Verso", "section"))
        layout.addWidget(self.back, 3)
        layout.addSpacing(2)
        layout.addWidget(self.tags)
        layout.addLayout(options)

    @property
    def kind(self) -> str:
        return "reversed" if self.reversed.isChecked() else "basic"

    @property
    def tag_list(self) -> list[str]:
        return split_tags(self.tags.text())

    def fill(self, front: str, back: str) -> None:
        """Troca os textos sem avisar `edited`, que indica só o que a pessoa digitou."""
        for field, text in ((self.front, front), (self.back, back)):
            field.blockSignals(True)
            field.setPlainText(text)
            field.blockSignals(False)

    def load(self, note, deck: str) -> None:
        self.fill(note["front"], note["back"])
        self.tags.setText(note["tags"])
        self.deck.set_name(deck)
        self.reversed.blockSignals(True)
        self.reversed.setChecked(note["kind"] == "reversed")
        self.reversed.blockSignals(False)


class ImportedFields(QWidget):
    """Todos os campos de uma nota importada, com o HTML à vista."""

    edited = Signal()

    def __init__(self, cards: CardsController):
        super().__init__()
        self._fields: list[QPlainTextEdit] = []
        self._area = QScrollArea()
        self._area.setWidgetResizable(True)
        self.tags = QLineEdit()
        self.tags.setObjectName("field")
        self.tags.setAccessibleName("Etiquetas")
        self.tags.setPlaceholderText("Etiquetas, separadas por espaço")
        self.tags.textEdited.connect(lambda _: self.edited.emit())
        self.deck = DeckButton(cards)
        self.deck.chosen.connect(self.edited)
        self._type = label(name="hint")
        options = QHBoxLayout()
        options.addWidget(self.deck)
        options.addStretch(1)
        options.addWidget(self._type)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._area, 1)
        layout.addWidget(self.tags)
        layout.addLayout(options)

    def load(self, notetype: dict, values: list[str], tags: str, deck: str) -> None:
        stage = QWidget()
        stage.setObjectName("stage")
        layout = QVBoxLayout(stage)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(6)
        self._fields = []
        for name, value in zip(field_names(notetype), values):
            field = QPlainTextEdit(value)
            field.setAccessibleName(name)
            field.setTabChangesFocus(True)
            field.setFixedHeight(64 if len(value) < 90 else 110)
            field.textChanged.connect(self.edited)
            self._fields.append(field)
            layout.addWidget(label(name, "section"))
            layout.addWidget(field)
        layout.addStretch(1)
        self._area.setWidget(stage)
        self.tags.setText(tags)
        self.deck.set_name(deck)
        self._type.setText(notetype["name"])

    @property
    def values(self) -> list[str]:
        return [field.toPlainText() for field in self._fields]


class NoteEditor(QStackedWidget):
    """Edita qualquer nota: frente e verso, ou os campos do tipo importado."""

    edited = Signal()

    def __init__(self, cards: CardsController):
        super().__init__()
        self._store = cards.store
        self.simple, self.imported = CardFields(cards), ImportedFields(cards)
        self._note_id, self._deck = 0, ""
        for fields in (self.simple, self.imported):
            fields.edited.connect(self.edited)
            self.addWidget(fields)

    def load(self, note_id: int, deck: str) -> None:
        note = self._store.note(note_id)
        self._note_id, self._deck = note_id, deck
        if note["kind"] == IMPORTED:
            self.imported.load(*self._store.content(note_id), note["tags"], deck)
            self.setCurrentWidget(self.imported)
        else:
            self.simple.load(note, deck)
            self.setCurrentWidget(self.simple)

    @property
    def valid(self) -> bool:
        if self.currentWidget() is self.imported:
            return any(value.strip() for value in self.imported.values)
        return bool(self.simple.front.toPlainText().strip())

    def save(self) -> bool:
        """Grava a nota. Retorna se surgiram ou sumiram cartões."""
        store, fields = self._store, self.currentWidget()
        before = store.card_count(self._note_id)
        tags = split_tags(fields.tags.text())
        if fields is self.imported:
            store.update_fields(self._note_id, fields.values, tags)
        else:
            store.update_note(
                self._note_id, fields.front.toPlainText(), fields.back.toPlainText(), tags, fields.kind
            )
        if fields.deck.name != self._deck:
            store.move_note(self._note_id, store.deck_named(fields.deck.name))
            self._deck = fields.deck.name
        return store.card_count(self._note_id) != before
