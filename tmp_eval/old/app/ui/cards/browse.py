from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...cards.controller import CardsController
from ...cards.notetypes import IMPORTED
from ...cards.store import describe_state, split_tags, title
from ..theme import SOFT
from ..widgets import ActionButton, ElidedLabel, ItemDelegate, TabButton, label, separator
from .fields import NoteEditor, TextDialog, deck_menu, open_menu
from .view import CardView

FILTERS = (
    ("Novos", "is:new"),
    ("Em aprendizagem", "is:learn"),
    ("Em revisão", "is:review"),
    ("Para hoje", "is:due"),
    ("Suspensos", "is:suspended"),
)


def _term(field: str, value: str) -> str:
    return f'{field}:"{value}"' if " " in value else f"{field}:{value}"


class BrowseView(QWidget):
    """Todos os cartões, com busca, edição e ações em grupo."""

    closed = Signal()
    create = Signal()

    def __init__(self, cards: CardsController):
        super().__init__()
        self._cards, self._store = cards, cards.store
        self._note_id: int | None = None  # nota aberta no editor
        self._dirty = False  # há alterações por gravar

        back = ActionButton("Baralhos", "Esc")
        back.clicked.connect(self.closed)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setStyleSheet("padding: 0 8px;")
        self.search.setPlaceholderText("Buscar por texto, tag: ou deck:")
        self.search.setToolTip("Aceita a busca do Anki: deck:Inglês tag:leitura is:due -palavra")
        self.search.setFixedHeight(52)
        self._typing = QTimer(self, singleShot=True, interval=200)
        self._typing.timeout.connect(self.reload)
        self.search.textChanged.connect(self._typing.start)
        self._filter = ActionButton("Filtrar ▾")
        self._filter.clicked.connect(self._open_filters)
        header = QHBoxLayout()
        header.setContentsMargins(10, 0, 10, 0)
        header.setSpacing(4)
        header.addWidget(back)
        header.addWidget(self.search, 1)
        header.addWidget(self._filter)

        self.list = QListWidget()
        self.list.setItemDelegate(ItemDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setFixedWidth(320)
        self.list.itemSelectionChanged.connect(self._on_selection)
        left = QVBoxLayout()
        left.setContentsMargins(10, 10, 10, 10)
        left.addWidget(self.list)

        self.fields = NoteEditor(cards)
        self.view = CardView(cards)
        self._previewing: dict[bool, bool] = {True: True, False: False}  # por tipo: importado começa em Ver
        self._see, self._edit = TabButton("Ver", ""), TabButton("Editar", "")
        self._see.clicked.connect(lambda: self._set_preview(True))
        self._edit.clicked.connect(lambda: self._set_preview(False))
        self._listen = ActionButton("Ouvir", "Ctrl R")
        self._listen.clicked.connect(self.view.play_all)
        modes = QHBoxLayout()
        modes.setContentsMargins(0, 0, 0, 0)
        modes.setSpacing(4)
        modes.addWidget(self._see)
        modes.addWidget(self._edit)
        modes.addStretch(1)
        modes.addWidget(self._listen)
        self._modes = QWidget()
        self._modes.setLayout(modes)
        self._saving = QTimer(self, singleShot=True, interval=500)
        self._saving.timeout.connect(self.save)
        self.fields.edited.connect(self._on_edited)
        self._message = label(name="hint")
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._right = QStackedWidget()
        self._right.addWidget(self.fields)
        self._right.addWidget(self.view)
        self._right.addWidget(self._message)
        right = QVBoxLayout()
        right.setContentsMargins(20, 10, 14, 12)
        right.setSpacing(8)
        right.addWidget(self._modes)
        right.addWidget(self._right)
        middle = QHBoxLayout()
        middle.setSpacing(0)
        middle.addLayout(left)
        middle.addWidget(separator(vertical=True))
        middle.addLayout(right, 1)

        self._status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._delete = ActionButton("Excluir")
        self._delete.clicked.connect(self._delete_selected)
        self._confirm = QTimer(self, singleShot=True, interval=4000)
        self._confirm.timeout.connect(lambda: self._delete.set_action("Excluir"))
        self._suspend = ActionButton("Suspender")
        self._suspend.clicked.connect(self._toggle_suspended)
        self._more = ActionButton("Mais ▾")
        self._more.clicked.connect(self._open_menu)
        add = ActionButton("Adicionar", "Ctrl N", strong=True)
        add.clicked.connect(self.create)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 8, 10, 8)
        footer.setSpacing(4)
        footer.addWidget(self._status, 1)
        for button in (self._delete, self._more, self._suspend, add):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(separator())
        layout.addLayout(middle, 1)
        layout.addWidget(separator())
        layout.addLayout(footer)

    def open(self, deck_id: int | None) -> None:
        query = _term("deck", self._store.deck(deck_id)["name"]) + " " if deck_id is not None else ""
        self.search.setText(query)
        self.reload()
        self.search.setFocus()

    # ---------- lista ----------

    def reload(self) -> None:
        self._typing.stop()
        self.save()
        selected = set(self.selected())
        rows = self._store.search(self.search.text())
        self.list.blockSignals(True)
        self.list.clear()
        for card in rows:
            item = QListWidgetItem()
            self._describe(item, card)
            self.list.addItem(item)
            if card["id"] in selected:
                item.setSelected(True)
        if not self.list.selectedItems() and rows:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._on_selection()

    @staticmethod
    def _describe(item: QListWidgetItem, card) -> None:
        item.setText(title(card))
        item.setData(Qt.ItemDataRole.UserRole, card["id"])
        parts = [card["deck"].rsplit("::", 1)[-1], describe_state(card), card["tags"].replace(" ", ", ")]
        if card["side"]:
            parts.insert(1, f"cartão {card['side'] + 1}")
        item.setData(ItemDelegate.SUBTITLE, "  ·  ".join(filter(None, parts)))

    def selected(self) -> list[int]:
        return [item.data(Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()]

    def _on_selection(self) -> None:
        self.save()
        ids = self.selected()
        card = self._store.card(ids[0]) if len(ids) == 1 else None
        self._note_id = card["note_id"] if card else None
        self._modes.setVisible(card is not None)
        if card:
            self.fields.load(card["note_id"], card["deck"])
        elif ids:
            self._message.setText(f"{len(ids)} cartões selecionados")
        else:
            self._message.setText("Nenhum cartão encontrado." if self.search.text().strip() else "Nenhum cartão ainda.")
        self._show_card(card)
        for button in (self._delete, self._more, self._suspend):
            button.setEnabled(bool(ids))
        suspended = bool(ids) and all(self._store.card(i)["suspended"] for i in ids[:200])
        self._suspend.set_action("Reativar" if suspended else "Suspender")
        self._confirm.stop()
        self._delete.set_action("Excluir")
        total = self.list.count()
        count = f"{total} {'cartão' if total == 1 else 'cartões'}"
        self._status.show_text(f"{len(ids)} de {count}" if len(ids) > 1 else count, SOFT)

    def _show_card(self, card) -> None:
        self._cards.player.stop()
        preview = card is not None and self._previewing[card["note_kind"] == IMPORTED]
        self._see.setChecked(preview)
        self._edit.setChecked(not preview)
        if preview:
            self.view.show_card(card, answer=True)
        self._listen.setVisible(preview and self.view.has_sound)
        self._right.setCurrentWidget(self._message if card is None else self.view if preview else self.fields)

    def _set_preview(self, preview: bool) -> None:
        self.save()
        ids = self.selected()
        if len(ids) == 1 and (card := self._store.card(ids[0])):
            self._previewing[card["note_kind"] == IMPORTED] = preview
            self._show_card(card)

    def listen(self) -> None:
        if self._listen.isVisible():
            self.view.play_all()

    def _open_filters(self) -> None:
        def add(term: str) -> None:
            self.search.setText(f"{self.search.text().strip()} {term} ".lstrip())
            self.search.setFocus()

        menu = QMenu(self)
        menu.addAction("Limpar", self.search.clear)
        menu.addSeparator()
        for name, term in FILTERS:
            menu.addAction(name, lambda term=term: add(term))
        for name, field, values in (
            ("Baralho", "deck", [deck["name"] for deck in self._store.decks()]),
            ("Etiqueta", "tag", self._store.tags()),
        ):
            submenu = menu.addMenu(name)
            submenu.setEnabled(bool(values))
            for value in values:
                submenu.addAction(value.replace("&", "&&"), lambda t=_term(field, value): add(t))
        open_menu(self._filter, menu, above=False)

    # ---------- edição ----------

    def _on_edited(self) -> None:
        self._dirty = True
        self._saving.start()

    def save(self) -> None:
        """Grava a nota aberta, se tiver sido alterada."""
        if not self._dirty:
            return
        self._dirty = False
        self._saving.stop()
        note_id = self._note_id
        if note_id is None or not self.fields.valid:
            return
        if self.fields.save():
            QTimer.singleShot(0, self.reload)  # apareceu ou sumiu um cartão
            return
        for row in range(self.list.count()):
            card = self._store.card(self.list.item(row).data(Qt.ItemDataRole.UserRole))
            if card is not None and card["note_id"] == note_id:
                self._describe(self.list.item(row), card)

    # ---------- ações em grupo ----------

    def _toggle_suspended(self) -> None:
        self.save()
        self._store.set_suspended(self.selected(), self._suspend.text() == "Suspender")
        self.reload()

    def _open_menu(self) -> None:
        self.save()
        store, ids = self._store, self.selected()

        def tag(add: bool) -> None:
            name = "Adicionar etiqueta" if add else "Remover etiqueta"
            for value in split_tags(TextDialog.ask(self.window(), name, "Aplicar")):
                store.change_tag(ids, value, add)
            self.reload()

        def move(deck_id: int) -> None:
            store.move(ids, deck_id)
            self.reload()

        def reset() -> None:
            store.reset(ids)
            self.reload()

        menu = QMenu(self)
        decks = deck_menu(self, self._cards, move)
        decks.setTitle("Mudar de baralho")
        menu.addMenu(decks)
        menu.addAction("Adicionar etiqueta…", lambda: tag(True))
        menu.addAction("Remover etiqueta…", lambda: tag(False))
        menu.addSeparator()
        menu.addAction("Zerar o progresso", reset)
        menu.addAction("Selecionar tudo\tCtrl A", self.list.selectAll)
        open_menu(self._more, menu)

    def _delete_selected(self) -> None:
        ids = self.selected()
        if not ids:
            return
        if not self._confirm.isActive():  # o segundo clique confirma
            self._delete.set_action("Excluir de vez?" if len(ids) == 1 else f"Excluir {len(ids)} de vez?")
            self._confirm.start()
            return
        self._confirm.stop()
        self._dirty = False
        self._note_id = None
        self._store.delete_notes(ids)
        self._cards.clean_media()
        self.reload()
