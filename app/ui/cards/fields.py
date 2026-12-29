from collections.abc import Callable

from PySide6.QtCore import QPoint, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ...cards.controller import CardsController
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
