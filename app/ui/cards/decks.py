from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from ...cards.controller import CardsController
from ...cards.srs import Options
from ...cards.store import DeckNameTaken
from ...system import reveal
from ..theme import LEARNING, NEW, REVIEW, SOFT, TEXT
from ..widgets import ActionButton, ElidedLabel, TabButton, label, separator
from ..window import ConfirmDialog, Dialog
from .fields import TextDialog, open_menu

COLUMN = 84  # largura de cada contador
COLUMNS = (("Novos", NEW), ("Aprender", LEARNING), ("Revisar", REVIEW))


class DeckDelegate(QStyledItemDelegate):
    """Nome do baralho, recuado conforme o nível, e os três contadores."""

    COUNTS = Qt.ItemDataRole.UserRole + 1
    LEVEL = Qt.ItemDataRole.UserRole + 2

    def sizeHint(self, _option, _index) -> QSize:
        return QSize(0, 42)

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
        font.setPixelSize(14)
        painter.setFont(font)
        painter.setPen(QColor(TEXT))
        left = area.left() + 12 + 20 * index.data(self.LEVEL)
        line = QRect(left, area.top(), area.right() - 3 * COLUMN - left - 12, area.height())
        name = QFontMetrics(font).elidedText(index.data(), Qt.TextElideMode.ElideRight, line.width())
        painter.drawText(line, Qt.AlignmentFlag.AlignVCenter, name)
        for i, (count, (_, color)) in enumerate(zip(index.data(self.COUNTS), COLUMNS)):
            painter.setPen(QColor(color if count else "#6f6f6f"))
            cell = QRect(area.right() - (3 - i) * COLUMN, area.top(), COLUMN - 12, area.height())
            painter.drawText(cell, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(count))
        painter.restore()


class OptionsDialog(Dialog):
    """Limites do dia e intervalos de um baralho."""

    FIELDS = (
        ("new_per_day", "Cartões novos por dia", 0),
        ("reviews_per_day", "Revisões por dia", 0),
        ("learning_steps", "Etapas para aprender, em minutos", None),
        ("relearning_steps", "Etapas para reaprender, em minutos", None),
        ("graduating_interval", "Primeiro intervalo, em dias", 1),
        ("easy_interval", "Intervalo ao responder Fácil, em dias", 1),
        ("maximum_interval", "Intervalo máximo, em dias", 1),
        ("leech_threshold", "Erros até marcar como difícil (leech)", 1),
    )

    def __init__(self, parent: QWidget, name: str, options: Options):
        super().__init__(parent, f"Opções de {name}")
        self.options = options
        self.inputs: dict[str, QLineEdit] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(6)
        for row, (key, title, _) in enumerate(self.FIELDS):
            value = getattr(options, key)
            text = " ".join(f"{step:g}" for step in value) if isinstance(value, tuple) else str(value)
            field = QLineEdit(text)
            field.setObjectName("field")
            field.setFixedWidth(110)
            field.setAccessibleName(title)
            self.inputs[key] = field
            caption = label(title)
            caption.setMinimumWidth(260)
            grid.addWidget(caption, row, 0)
            grid.addWidget(field, row, 1)
        self.leeches = TabButton("Suspender os que forem marcados como difíceis", "")
        self.leeches.setAutoDefault(False)
        self.leeches.setChecked(options.suspend_leeches)
        self.status = label(name="hint")
        save = ActionButton("Salvar", "Enter", strong=True)
        save.setDefault(True)
        save.clicked.connect(self._save)
        cancel = ActionButton("Cancelar", "Esc")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        self.body.addLayout(grid)
        self.body.addSpacing(8)
        self.body.addWidget(self.leeches, 0, Qt.AlignmentFlag.AlignLeft)
        self.body.addSpacing(12)
        self.body.addLayout(buttons)

    def _save(self) -> None:
        values: dict = {"suspend_leeches": self.leeches.isChecked()}
        for key, title, minimum in self.FIELDS:
            text = self.inputs[key].text().replace(",", ".").strip()
            try:
                if minimum is None:
                    values[key] = tuple(float(part) for part in text.split())
                    valid = all(0 < step < 1440 * 30 for step in values[key])
                else:
                    values[key] = int(text)
                    valid = minimum <= values[key] <= 36_500
            except ValueError:
                valid = False
            if not valid:
                self.status.setText(f"Confira: {title.lower()}.")
                self.inputs[key].setFocus()
                return
        self.options = Options(**{**self.options.__dict__, **values})
        self.accept()


class DecksView(QWidget):
    """Lista de baralhos com o que há para hoje, e a exportação."""

    study = Signal(object)  # o id não cabe em um int do Qt
    browse = Signal(object)  # id do baralho, ou None para todos
    create = Signal()
    import_requested = Signal()

    def __init__(self, cards: CardsController):
        super().__init__()
        self._cards = cards
        self._file: Path | None = None  # último arquivo exportado

        titles = QHBoxLayout()
        titles.setContentsMargins(22, 10, 22, 0)
        titles.setSpacing(0)
        titles.addWidget(label("Baralho", "section"), 1)
        for name, _ in COLUMNS:
            title = label(name, "section")
            title.setFixedWidth(COLUMN)
            title.setAlignment(Qt.AlignmentFlag.AlignRight)
            title.setContentsMargins(0, 0, 1, 0)
            titles.addWidget(title)
        self._titles = QWidget()
        self._titles.setLayout(titles)
        self.list = QListWidget()
        self.list.setItemDelegate(DeckDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(lambda *_: self._show_current())
        self.list.itemDoubleClicked.connect(lambda _: self.start())
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self._empty = label(
            "Seus baralhos aparecem aqui.\n\nCrie cartões a partir de uma frase da Leitura, de uma conversa do"
            " Histórico ou em Adicionar, ou importe um baralho do Anki.",
            "hint",
        )
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content = QVBoxLayout()
        content.setContentsMargins(10, 4, 10, 10)
        content.addWidget(self.list, 1)
        content.addWidget(self._empty, 1)

        # Exportação em um clique, para o baralho escolhido ou para todos
        self._one, self._all = TabButton("Baralho", ""), TabButton("Todos", "")
        self._one.setChecked(True)
        self._one.clicked.connect(lambda: self._set_scope(everything=False))
        self._all.clicked.connect(lambda: self._set_scope(everything=True))
        self._exports = [
            ActionButton("Arquivo do Anki (.apkg)"),
            ActionButton("Planilha (.csv)"),
            ActionButton("Enviar ao Anki aberto"),
        ]
        for button, target, hint in zip(
            self._exports,
            ("apkg", "csv", "anki"),
            (
                "Para Anki no computador, AnkiWeb, AnkiDroid e AnkiMobile, com o progresso",
                "Texto com frente, verso, baralho e etiquetas",
                "Exige o Anki aberto com o complemento AnkiConnect",
            ),
        ):
            button.setToolTip(hint)
            button.clicked.connect(lambda _checked, target=target: self.export(target))
        self._reveal = ActionButton("Mostrar na pasta")
        self._reveal.clicked.connect(lambda: self._file and reveal(self._file))
        self._reveal.hide()
        export = QHBoxLayout()
        export.setContentsMargins(22, 8, 10, 0)
        export.setSpacing(4)
        export.addWidget(label("Exportar", "section"))
        export.addSpacing(6)
        for widget in (self._one, self._all):
            export.addWidget(widget)
        export.addSpacing(6)
        for widget in self._exports:
            export.addWidget(widget)
        export.addStretch(1)
        self._export_row = QWidget()
        self._export_row.setLayout(export)
        self._import = ActionButton("Importar baralho", "I")
        self._import.setToolTip("Pacotes do Anki, planilhas, textos ou o Anki aberto")
        self._import.clicked.connect(self.import_requested)

        self._status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self._more = ActionButton("Baralho ▾")
        self._more.clicked.connect(lambda: open_menu(self._more, self._deck_menu()))
        self._browse = ActionButton("Ver cartões", "B")
        self._browse.clicked.connect(self.open_browser)
        self._add = ActionButton("Adicionar", "A")
        self._add.clicked.connect(self.create)
        self._start = ActionButton("Estudar agora", "Enter", strong=True)
        self._start.clicked.connect(self.start)
        footer = QHBoxLayout()
        footer.setContentsMargins(22, 4, 10, 8)
        footer.setSpacing(4)
        footer.addWidget(self._status, 1)
        for button in (self._reveal, self._more, self._browse, self._import, self._add, self._start):
            footer.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._titles)
        layout.addLayout(content, 1)
        layout.addWidget(separator())
        layout.addWidget(self._export_row)
        layout.addLayout(footer)

        cards.changed.connect(self._refresh)
        cards.export_status.connect(lambda message: self.say(message))
        cards.exported.connect(self._on_exported)
        # Os contadores mudam com o tempo: cartões em aprendizagem vencem, o dia vira.
        self._clock = QTimer(self, interval=30_000)
        self._clock.timeout.connect(self._refresh)
        self._clock.start()

    # ---------- lista ----------

    def _refresh(self) -> None:
        if self.isVisible():
            self.reload()

    def reload(self) -> None:
        store, selected = self._cards.store, self.deck_id
        decks = store.decks()
        self.list.blockSignals(True)
        self.list.clear()
        names = {deck["name"].casefold() for deck in decks}
        for deck in sorted(decks, key=lambda d: [part.casefold() for part in d["name"].split("::")]):
            parts = deck["name"].split("::")
            nested = "::".join(parts[:-1]).casefold() in names
            counts = store.counts(deck["id"])
            item = QListWidgetItem(parts[-1] if nested else deck["name"])
            item.setToolTip(deck["name"])
            item.setData(Qt.ItemDataRole.UserRole, deck["id"])
            item.setData(DeckDelegate.LEVEL, len(parts) - 1 if nested else 0)
            item.setData(DeckDelegate.COUNTS, (counts.new, counts.learning, counts.review))
            self.list.addItem(item)
            if deck["id"] == selected:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None and decks:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        for widget in (self.list, self._titles, self._export_row, self._more, self._browse):
            widget.setVisible(bool(decks))
        self._empty.setVisible(not decks)
        self._show_current()

    @property
    def deck_id(self) -> int | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show_current(self) -> None:
        item = self.list.currentItem()
        self._start.setVisible(item is not None)
        self._start.setEnabled(item is not None and any(item.data(DeckDelegate.COUNTS)))
        for button in self._exports:
            button.setEnabled(not self._cards.exporting)
        if self._file is None and not self._cards.exporting:
            answers, seconds = self._cards.store.studied_today()
            minutes = max(1, round(seconds / 60))
            self.say(f"Hoje: {answers} respostas em {minutes} min" if answers else "")

    def say(self, message: str, important: bool = False) -> None:
        self._status.show_text(message, TEXT if important else SOFT)

    def start(self) -> None:
        if self.deck_id is not None and self._start.isEnabled():
            self.study.emit(self.deck_id)

    def open_browser(self) -> None:
        if self.deck_id is not None:
            self.browse.emit(self.deck_id)

    # ---------- baralho ----------

    def _context_menu(self, position) -> None:
        if self.list.itemAt(position):
            self._deck_menu().exec(self.list.viewport().mapToGlobal(position))

    def _deck_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Novo baralho…", self.new_deck)
        menu.addAction("Ver todos os cartões", lambda: self.browse.emit(None))
        menu.addSeparator()
        menu.addAction("Opções…", self._edit_options)
        menu.addAction("Renomear…", self._rename)
        menu.addAction("Excluir…", self._delete)
        return menu

    def new_deck(self) -> None:
        hint = "Use :: para criar um dentro de outro, como Inglês::Viagem."
        if name := TextDialog.ask(self.window(), "Novo baralho", "Criar", hint=hint):
            self._select(self._cards.store.deck_named(name))

    def _select(self, deck_id: int) -> None:
        self.reload()
        for row in range(self.list.count()):
            if self.list.item(row).data(Qt.ItemDataRole.UserRole) == deck_id:
                self.list.setCurrentRow(row)

    def _edit_options(self) -> None:
        store, deck_id = self._cards.store, self.deck_id
        name = store.deck(deck_id)["name"]
        dialog = OptionsDialog(self.window(), name, store.options(deck_id))
        if dialog.exec():
            store.set_options(deck_id, dialog.options)
            self.reload()

    def _rename(self) -> None:
        store, deck_id = self._cards.store, self.deck_id
        name = TextDialog.ask(self.window(), "Renomear baralho", "Salvar", text=store.deck(deck_id)["name"])
        if not name:
            return
        try:
            store.rename_deck(deck_id, name)
            self.reload()
        except DeckNameTaken:
            self.say("Já existe um baralho com esse nome.", True)

    def _delete(self) -> None:
        store, deck_id = self._cards.store, self.deck_id
        deck = store.deck(deck_id)
        family = store.family(deck_id)
        total = sum(d["cards"] for d in store.decks() if d["id"] in family)
        inside = f" e os {len(family) - 1} baralhos dentro dele" if len(family) > 2 else (
            " e o baralho dentro dele" if len(family) == 2 else ""
        )
        dialog = ConfirmDialog(
            self.window(),
            f"Excluir {deck['name']}?",
            f"O baralho{inside} e {total} {'cartão será apagado' if total == 1 else 'cartões serão apagados'},"
            " com todo o progresso. Não é possível desfazer.",
            accept="Excluir",
            reject="Cancelar",
        )
        if dialog.exec():
            store.delete_deck(deck_id)
            self._cards.clean_media()
            self._cards.changed.emit()

    # ---------- exportação ----------

    def _set_scope(self, everything: bool) -> None:
        self._one.setChecked(not everything)
        self._all.setChecked(everything)

    def export(self, target: str) -> None:
        self._file = None
        self._reveal.hide()
        self._cards.export(target, None if self._all.isChecked() else self.deck_id)
        if self._cards.exporting:
            for button in self._exports:
                button.setEnabled(False)

    def _on_exported(self, message: str, path: Path | None) -> None:
        self._file = path
        self._reveal.setVisible(path is not None)
        self._show_current()
        self.say(message, True)
        self._status.setToolTip(str(path or message))

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._file = None
        self._reveal.hide()
