"""Janela de importação: escolher a origem, conferir o resumo, importar e ver o resultado."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...cards.controller import CardsController
from ...cards.importer import NEW, SKIP, UPDATE, ImportOptions, Report
from ...cards.notetypes import BUILTIN, field_names, strip_html
from ...cards.package import Package
from ...cards.textfile import DECK, GUID, IGNORE, NOTETYPE, SEPARATORS, TAGS, TextFile
from ..theme import SOFT, TEXT
from ..widgets import ActionButton, ElidedLabel, ItemDelegate, TabButton, label
from ..window import Dialog
from .create import Choice
from .fields import DeckButton, open_menu

SUFFIXES = (".apkg", ".colpkg", ".txt", ".csv", ".tsv")
POLICIES = (UPDATE, SKIP, NEW)
SPECIAL = {IGNORE: "Ignorar", TAGS: "Etiquetas", DECK: "Baralho", NOTETYPE: "Tipo de nota", GUID: "Identificador"}
PREVIEW_ROWS = 6
BUILTIN_NAMES = {
    BUILTIN["basic"]["id"]: "frente e verso",
    BUILTIN["reversed"]["id"]: "frente e verso, também invertido",
    BUILTIN["cloze"]["id"]: "lacunas (cloze)",
}


def dropped_file(event) -> Path | None:
    files = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
    return next((path for path in files if path.suffix.lower() in SUFFIXES), None)


def type_name(notetype: dict) -> str:
    return BUILTIN_NAMES.get(notetype["id"], notetype["name"]).replace("&", "&&")


def count(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}".replace(",", ".")


class ColumnMap(QWidget):
    """Primeiras linhas de um arquivo de texto, com o destino de cada coluna no cabeçalho."""

    def __init__(self, on_change: Callable[[], None]):
        super().__init__()
        self._on_change = on_change
        self._file: TextFile | None = None
        self._notetype: dict = BUILTIN["basic"]
        self.targets: list[str] = []
        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().hide()
        self.table.setFixedHeight(38 + 28 * PREVIEW_ROWS + 10)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)

    def show_file(self, file: TextFile, notetype: dict, keep: bool = False) -> None:
        """keep mantém as escolhas já feitas, quando só a aparência do texto mudou."""
        self._file, self._notetype = file, notetype
        if not keep:
            self.targets = file.guess_columns(notetype)
        rows = file.rows[:PREVIEW_ROWS]
        self.table.clear()
        self.table.setColumnCount(file.width)
        self.table.setRowCount(len(rows) + 1)
        self.table.setRowHeight(0, 36)
        for column in range(file.width):
            self.table.setColumnWidth(column, max(130, 590 // max(1, file.width)))
            button = ActionButton("", strong=True)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked, b=button, c=column: open_menu(b, self._menu(b, c), above=False))
            self.table.setCellWidget(0, column, button)
        for i, row in enumerate(rows, 1):
            self.table.setRowHeight(i, 28)
            for column, text in enumerate(row[: file.width]):
                item = QTableWidgetItem(strip_html(text) if file.is_html else " ".join(text.split()))
                item.setToolTip(text[:500])
                self.table.setItem(i, column, item)
        self._name_buttons()

    def _name_buttons(self) -> None:
        for column, target in enumerate(self.targets):
            self.table.cellWidget(0, column).set_action(f"{SPECIAL.get(target, target)} ▾")
        self._on_change()

    def _menu(self, parent: QWidget, column: int) -> QMenu:
        menu = QMenu(parent)
        for name in field_names(self._notetype):
            menu.addAction(name.replace("&", "&&"), lambda name=name: self._choose(column, name))
        menu.addSeparator()
        for target, name in SPECIAL.items():
            menu.addAction(name, lambda target=target: self._choose(column, target))
        return menu

    def _choose(self, column: int, target: str) -> None:
        if target != IGNORE:  # cada destino recebe uma coluna só
            self.targets = [IGNORE if current == target else current for current in self.targets]
        self.targets[column] = target
        self._name_buttons()

    @property
    def ready(self) -> bool:
        return NOTETYPE in self.targets or field_names(self._notetype)[0] in self.targets


class ImportDialog(Dialog):
    """Fluxo completo. Com `path`, começa pela leitura do arquivo."""

    def __init__(self, parent: QWidget, cards: CardsController, path: Path | None = None, deck: str = ""):
        super().__init__(parent, "Importar baralho")
        self._cards = cards
        self._content: Package | TextFile | None = None
        self._notetype: dict = BUILTIN["basic"]
        self.report: Report | None = None
        self.setAcceptDrops(True)

        self._source, self._decks = self._source_page(), self._decks_page()
        self._work, self._review = self._work_page(), self._review_page(deck)
        self._result = label()
        self._result.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._pages = (self._source, self._decks, self._work, self._review, self._result)
        self._page = self._source
        for page in self._pages:
            page.setMinimumWidth(620)
            page.hide()
            self.body.addWidget(page, 1)
        self.status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self.accept_button = ActionButton("Importar", "Ctrl Enter", strong=True)
        self.accept_button.setShortcut("Ctrl+Return")
        self.accept_button.clicked.connect(self._advance)
        self.reject_button = ActionButton("Cancelar", "Esc")
        self.reject_button.clicked.connect(self.reject)
        footer = QHBoxLayout()
        footer.setSpacing(4)
        footer.addWidget(self.status, 1)
        for button in (self.accept_button, self.reject_button):
            button.setAutoDefault(False)
            footer.addWidget(button)
        self.body.addSpacing(12)
        self.body.addLayout(footer)

        cards.import_progress.connect(self._on_progress)
        cards.import_ready.connect(self._on_ready)
        self.finished.connect(self._leave)
        self._open_page(self._source)
        if path is not None:
            self.open_file(path)

    def _leave(self) -> None:
        self._cards.import_progress.disconnect(self._on_progress)
        self._cards.import_ready.disconnect(self._on_ready)
        self._cards.finish_import()

    # ---------- páginas ----------

    def _source_page(self) -> QWidget:
        file = ActionButton("Escolher arquivo…", strong=True)
        file.clicked.connect(self.choose_file)
        anki = ActionButton("Buscar no Anki aberto")
        anki.setToolTip("Exige o complemento AnkiConnect (código 2055492159)")
        anki.clicked.connect(self._cards.list_anki_decks)
        anki.clicked.connect(lambda: self._start("Conectando ao Anki…"))
        row = QHBoxLayout()
        row.setSpacing(4)
        for button in (file, anki):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch(1)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(
            label(
                "Pacotes do Anki (.apkg e .colpkg), com áudios, imagens e progresso, ou textos (.txt, .csv e .tsv)."
                " Você também pode arrastar o arquivo para cá.",
                "hint",
            )
        )
        layout.addLayout(row)
        return page

    def _decks_page(self) -> QWidget:
        self.deck_list = QListWidget()
        self.deck_list.setItemDelegate(ItemDelegate(self.deck_list))
        self.deck_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.deck_list.setMouseTracking(True)
        self.deck_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.deck_list.setMinimumHeight(300)
        self.deck_list.itemClicked.connect(self._toggle_deck)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label("Baralhos no Anki. Cada um traz também os que ficam dentro dele.", "hint"))
        layout.addWidget(self.deck_list, 1)
        return page

    def _work_page(self) -> QWidget:
        self._step = label()
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(4)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 8, 8)
        layout.setSpacing(12)
        layout.addWidget(self._step)
        layout.addWidget(self._bar)
        return page

    def _review_page(self, deck: str) -> QWidget:
        self._summary = label()
        self._separator = ActionButton("")
        self._separator.clicked.connect(lambda: open_menu(self._separator, self._separator_menu(), above=False))
        self._type = ActionButton("")
        self._type.clicked.connect(lambda: open_menu(self._type, self._type_menu(), above=False))
        self._html = TabButton("Interpretar HTML", "Desligado, as marcas de HTML aparecem como texto")
        self._html.toggled.connect(self._set_html)
        for button in (self._separator, self._type, self._html):
            button.setAutoDefault(False)
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(self._type)
        row.addWidget(self._separator)
        row.addStretch(1)
        row.addWidget(self._html)
        self.columns = ColumnMap(self._update_accept)
        self._text = QWidget()
        text = QVBoxLayout(self._text)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        text.addLayout(row)
        text.addWidget(self.columns)

        self.duplicates = Choice(["Atualizar", "Ignorar", "Importar como novas"], lambda: None)
        self.progress = Choice(["Manter o do Anki", "Começar do zero"], lambda: None)
        self.destination = Choice(["Os mesmos do arquivo", "Um só"], self._update_destination)
        self.deck = DeckButton(self._cards)
        self.deck.set_name(deck or "Importados")
        self._progress_row = QWidget()

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self._summary)
        layout.addSpacing(8)
        layout.addWidget(self._text)
        self._spacing(layout, "Notas que já estão no app", self.duplicates)
        progress = QVBoxLayout(self._progress_row)
        progress.setContentsMargins(0, 0, 0, 0)
        progress.setSpacing(4)
        self._spacing(progress, "Progresso de estudo", self.progress)
        layout.addWidget(self._progress_row)
        destination = QHBoxLayout()
        destination.setSpacing(4)
        destination.addWidget(self.destination)
        destination.addWidget(self.deck)
        destination.addStretch(1)
        layout.addSpacing(6)
        layout.addWidget(label("Baralhos", "section"))
        layout.addLayout(destination)
        layout.addStretch(1)
        return page

    @staticmethod
    def _spacing(layout: QVBoxLayout, title: str, widget: QWidget) -> None:
        layout.addSpacing(6)
        layout.addWidget(label(title, "section"))
        layout.addWidget(widget)

    def _open_page(self, page: QWidget) -> None:
        self._page.hide()
        self._page = page
        page.show()
        done = page is self._result
        self.accept_button.setVisible(page in (self._decks, self._review))
        self.accept_button.set_action("Continuar" if page is self._decks else "Importar", "Ctrl Enter")
        self.reject_button.set_action("Concluir" if done else "Cancelar", "Esc")
        self.say("")
        self._update_accept()
        if page in (self._decks, self._review):
            self.accept_button.setFocus()
        self.layout().activate()
        self.resize(self.sizeHint())  # a janela acompanha o tamanho de cada página

    def say(self, message: str, important: bool = False) -> None:
        self.status.show_text(message, TEXT if important else SOFT)

    # ---------- origem ----------

    def choose_file(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in SUFFIXES)
        path, _ = QFileDialog.getOpenFileName(self, "Importar baralho", "", f"Baralhos e textos ({patterns})")
        if path:
            self.open_file(Path(path))

    def open_file(self, path: Path) -> None:
        self._start("Lendo o arquivo…")
        self._cards.open_file(path)

    def dragEnterEvent(self, event) -> None:
        if self._page is self._source and dropped_file(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if path := dropped_file(event):
            self.open_file(path)

    def _toggle_deck(self, item: QListWidgetItem) -> None:
        item.setData(ItemDelegate.CHECKED, not item.data(ItemDelegate.CHECKED))
        self._update_accept()

    def _chosen_decks(self) -> list[str]:
        items = [self.deck_list.item(i) for i in range(self.deck_list.count())]
        names = [item.data(Qt.ItemDataRole.UserRole) for item in items if item.data(ItemDelegate.CHECKED)]
        # Um baralho já traz os que estão dentro dele.
        return [name for name in names if not any(name.startswith(f"{other}::") for other in names)]

    # ---------- andamento ----------

    def _start(self, message: str) -> None:
        self._step.setText(message)
        self._bar.setRange(0, 0)
        self._open_page(self._work)

    def _on_progress(self, message: str, done: int, total: int) -> None:
        self._step.setText(message)
        self._bar.setRange(0, total)
        self._bar.setValue(done)

    def _advance(self) -> None:
        page = self._page
        if not self.accept_button.isEnabled():
            return
        if page is self._decks:
            self._start("Recebendo do Anki…")
            self._cards.open_anki(self._chosen_decks())
        elif page is self._review:
            self._import()

    def _import(self) -> None:
        single = self.destination.index == 1
        options = ImportOptions(
            duplicates=POLICIES[self.duplicates.index],
            keep_progress=self.progress.index == 0,
            deck=self.deck.name if single else "",
        )
        content = self._content
        if isinstance(content, TextFile):
            file, targets, notetype = content, list(self.columns.targets), self._notetype
            notetypes, fallback = dict(self._cards.store.notetypes), self.deck.name
            content = lambda: file.package(targets, notetype, notetypes, file.deck or fallback)  # noqa: E731
        self._start("Preparando…")
        self._cards.import_package(content, options)

    def _on_ready(self, kind: str, result, error: str) -> None:
        if error:
            self._open_page(self._review if kind == "run" else self._source)
            self.say(error, True)
        elif kind == "decks":
            self.deck_list.clear()
            for name in result:
                item = QListWidgetItem(name.rsplit("::", 1)[-1])
                item.setData(Qt.ItemDataRole.UserRole, name)
                item.setData(ItemDelegate.SUBTITLE, name)
                item.setData(ItemDelegate.CHECKED, False)
                self.deck_list.addItem(item)
            self._open_page(self._decks)
        elif kind == "open":
            self._show_content(*result)
        else:
            self.report = result
            self._result.setText(_describe(result))
            self._open_page(self._result)

    # ---------- resumo ----------

    def _show_content(self, content: Package | TextFile, known: int) -> None:
        self._content = content
        text = isinstance(content, TextFile)
        self._text.setVisible(text)
        self._progress_row.setVisible(not text and content.has_progress)
        if text:
            if content.policy.startswith("keep"):
                self.duplicates.select(POLICIES.index(NEW if "both" in content.policy else SKIP))
            wanted = content.notetype.casefold()
            types = self._cards.store.notetypes.values()
            self._notetype = next((t for t in types if t["name"].casefold() == wanted), BUILTIN["basic"])
            self._html.blockSignals(True)
            self._html.setChecked(content.is_html)
            self._html.blockSignals(False)
            self._show_text()
            if not content.deck and DECK not in content.columns.values():
                self.destination.select(1)
        else:
            parts = [
                count(len(content.notes), "nota", "notas"),
                count(len(content.cards), "cartão", "cartões"),
                count(len(content.media), "arquivo de mídia", "arquivos de mídia"),
            ]
            used = {content.decks.get(card.deck_id, "") for card in content.cards}
            lines = [", ".join(parts) + "."]
            names = sorted(filter(None, used), key=str.casefold)
            lines.append(f"Baralhos: {', '.join(names[:6])}{f' e mais {len(names) - 6}' if len(names) > 6 else ''}.")
            if known:
                lines.append(f"{count(known, 'nota já está', 'notas já estão')} no app.")
            self._summary.setText("\n".join(lines))
        self._update_destination()
        self._open_page(self._review)

    def _show_text(self, keep: bool = False) -> None:
        file = self._content
        self._summary.setText(f"{file.path.name}: {count(len(file.rows), 'linha', 'linhas')}. Confira o destino de cada coluna.")
        self._separator.set_action(f"Separador: {SEPARATORS[file.separator].lower()} ▾")
        self._type.set_action(f"Tipo: {type_name(self._notetype)} ▾")
        self.columns.show_file(file, self._notetype, keep)

    def _separator_menu(self) -> QMenu:
        menu = QMenu(self)
        for separator, name in SEPARATORS.items():
            menu.addAction(name, lambda separator=separator: self._set_separator(separator))
        return menu

    def _set_separator(self, separator: str) -> None:
        self._content.split(separator)
        self._show_text()

    def _type_menu(self) -> QMenu:
        menu = QMenu(self)
        for notetype in self._cards.store.notetypes.values():
            menu.addAction(type_name(notetype), lambda t=notetype: self._set_type(t))
        return menu

    def _set_type(self, notetype: dict) -> None:
        self._notetype = notetype
        self._show_text()

    def _set_html(self, on: bool) -> None:
        self._content.is_html = on
        self._show_text(keep=True)

    def _update_destination(self) -> None:
        self.deck.setVisible(self.destination.index == 1)

    def _update_accept(self) -> None:
        page = self._page
        ready = True
        if page is self._decks:
            ready = bool(self._chosen_decks())
        elif page is self._review and isinstance(self._content, TextFile):
            ready = self.columns.ready
            self.say("" if ready else "Escolha a coluna do primeiro campo.")
        if hasattr(self, "accept_button"):
            self.accept_button.setEnabled(ready)


def _describe(report: Report) -> str:
    lines = [
        f"{count(report.read, 'nota lida', 'notas lidas')}: "
        + ", ".join(
            (
                count(report.added, "nova", "novas"),
                count(report.updated, "atualizada", "atualizadas"),
                count(report.ignored, "ignorada", "ignoradas"),
            )
        )
        + ".",
        f"{count(report.cards, 'cartão criado', 'cartões criados')}.",
    ]
    if report.media_new or report.media_known:
        known = f", {count(report.media_known, 'já estava', 'já estavam')} no app" if report.media_known else ""
        lines.append(f"{count(report.media_new, 'arquivo de mídia importado', 'arquivos de mídia importados')}{known}.")
    if report.media_failed:
        lines.append(f"{count(report.media_failed, 'arquivo de mídia não pôde', 'arquivos de mídia não puderam')} ser lidos.")
    return "\n".join(lines)
