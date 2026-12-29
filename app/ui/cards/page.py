from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout

from ...cards.controller import CardsController
from ...cards.srs import Rating
from ..window import Page
from .browse import BrowseView
from .create import CardDialog
from .decks import DecksView
from .importing import ImportDialog, dropped_file
from .study import StudyView


class CardsPage(Page):
    """Cartões: baralhos, estudo e navegador."""

    TITLE = "Cartões"
    SIZE = QSize(900, 600)
    MINIMUM = QSize(780, 480)

    def __init__(self, cards: CardsController):
        super().__init__()
        self._cards = cards
        self.decks, self.study, self.browser = DecksView(cards), StudyView(cards), BrowseView(cards)
        self._stack = QStackedWidget()
        for view in (self.decks, self.study, self.browser):
            self._stack.addWidget(view)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._stack)
        self.decks.study.connect(self.open_study)
        self.decks.browse.connect(self.open_browser)
        self.study.closed.connect(self.show_decks)
        self.browser.closed.connect(self.show_decks)
        self.decks.create.connect(self.create)
        self.decks.import_requested.connect(self.import_deck)
        self.setAcceptDrops(True)
        self.browser.create.connect(self.create)
        self.study.state_changed.connect(self.shortcuts_changed)

    def shortcuts(self):
        def on(view):
            return lambda: self._stack.currentWidget() is view

        decks, study, browser = self.decks, self.study, self.browser
        return [
            ("Return", decks.start, on(decks)),
            ("A", self.create, on(decks)),
            ("I", self.import_deck, on(decks)),
            ("B", decks.open_browser, on(decks)),
            ("Escape", lambda: self.window().hide(), on(decks)),
            ("Space", study.advance, on(study)),
            ("Return", study.advance, on(study)),
            *(
                (str(rating.value), lambda rating=rating: study.answer(rating), on(study))
                for rating in Rating
            ),
            ("Ctrl+Z", study.undo, on(study)),
            ("R", study.listen, on(study)),
            ("E", study.edit, on(study)),
            ("-", study.bury, on(study)),
            ("@", study.suspend, on(study)),
            ("Escape", self.show_decks, on(study)),
            ("Ctrl+N", self.create, on(browser)),
            ("Ctrl+R", browser.listen, on(browser)),
            ("Escape", self.show_decks, on(browser)),
        ]

    def opened(self) -> None:
        view = self._stack.currentWidget()
        if view is self.decks:
            self.decks.reload()
        elif view is self.browser:
            self.browser.reload()
        elif self.study.card is None:
            self.show_decks()

    def _open(self, view) -> None:
        self._stack.setCurrentWidget(view)
        self.shortcuts_changed.emit()

    def show_decks(self) -> None:
        self.browser.save()
        self.study.leave()
        self._open(self.decks)
        self.decks.reload()
        self.window().setFocus()

    def open_study(self, deck_id: int) -> None:
        self.study.begin(deck_id)
        self._open(self.study)

    def open_browser(self, deck_id: int | None) -> None:
        self.browser.open(deck_id)
        self._open(self.browser)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.study.leave()

    def dragEnterEvent(self, event) -> None:
        if dropped_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if path := dropped_file(event):
            self.import_deck(path)

    def import_deck(self, path: Path | None = None) -> None:
        self.browser.save()
        ImportDialog(self.window(), self._cards, path).exec()
        if self._stack.currentWidget() is self.browser:
            self.browser.reload()
        elif self._stack.currentWidget() is self.study:
            self.show_decks()  # o cartão que estava aberto pode ter mudado

    def create(self) -> None:
        dialog = CardDialog(self.window(), self._cards, repeat=True)
        if self.decks.deck_id is not None:
            dialog.fields.deck.set_name(self._cards.store.deck(self.decks.deck_id)["name"])
        dialog.exec()
        if self._stack.currentWidget() is self.browser:
            self.browser.reload()
