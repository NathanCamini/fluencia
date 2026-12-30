from collections.abc import Callable

from PySide6.QtCore import QObject, QSettings
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog

from ..cards.controller import CardsController
from ..controller import RUNNING, Controller, State
from ..reading.controller import ReadingController
from ..updater import Updater
from .cards.page import CardsPage
from .history import HistoryPage
from .reading import ReadingPage
from .talk import CompactWindow, TalkPage
from .window import ConfirmDialog, MainWindow, Panel

TALK, READING, HISTORY, CARDS = range(4)


class Shell(QObject):
    """Decide qual janela está visível e cuida da passagem de uma aba para outra."""

    def __init__(
        self,
        controller: Controller,
        reading: ReadingController,
        cards: CardsController,
        settings: QSettings,
        updater: Updater,
        warn: Callable[[str], None],
    ):
        super().__init__()
        self._controller, self._updater, self._settings = controller, updater, settings
        self._warn = warn
        self.on_top = settings.value("on_top", True, bool)
        self.talk = TalkPage(controller)
        self.reading = ReadingPage(reading, cards)
        self.history = HistoryPage(controller, cards)
        self.cards = CardsPage(cards)
        self.cards.study.silent = lambda: controller.state in RUNNING
        self._importing = lambda: cards.importing
        pages = [self.talk, self.reading, self.history, self.cards]
        self.main = MainWindow(settings, self.on_top, pages)
        self.main.leaving = self._may_open
        self.bar = CompactWindow(controller, settings, self.on_top)
        self._compact = settings.value("compact", False, bool) and self.main.index == TALK

        self.talk.compact.clicked.connect(self.switch)
        self.bar.expand.clicked.connect(self.switch)
        QShortcut(QKeySequence("Ctrl+H"), self.main, activated=lambda: self.open_tab(HISTORY))
        QShortcut(QKeySequence("Ctrl+H"), self.bar, activated=lambda: self.open_tab(HISTORY))
        QShortcut(QKeySequence("Ctrl+M"), self.main, activated=self.switch)
        QShortcut(QKeySequence("Ctrl+M"), self.bar, activated=self.switch)
        for keys, action, _ in self.talk.shortcuts():
            if keys != "Escape":
                QShortcut(QKeySequence(keys), self.bar, activated=action)
        QShortcut(QKeySequence("Escape"), self.bar, activated=self._escape_bar)

        self.main.update_button.clicked.connect(updater.download)
        updater.found.connect(lambda _: self._show_update())
        updater.progress.connect(self._on_update_progress)
        updater.failed.connect(lambda _: self._show_update())
        updater.downloaded.connect(self._install_update)
        controller.state_changed.connect(lambda *_: self._show_update())

    @property
    def window(self) -> Panel:
        return self.bar if self._compact else self.main

    # ---------- janela ----------

    def show(self) -> None:
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def toggle_visible(self) -> None:
        # Sem "Sempre visível", a janela pode estar aberta atrás de outra: nesse caso, traz para a frente.
        if self.window.isVisible() and (self.on_top or self.window.isActiveWindow()):
            self.window.hide()
        else:
            self.show()

    def switch(self) -> None:
        """Alterna entre a janela e a barra compacta, que só existe para a conversa."""
        if self._compact or self.main.index == TALK:
            visible = self.window.isVisible()
            self._set_compact(not self._compact)
            if visible:
                self.show()

    def _set_compact(self, compact: bool) -> None:
        self.window.hide()
        self._compact = compact
        self._settings.setValue("compact", compact)

    def set_on_top(self, on_top: bool) -> None:
        self.on_top = on_top
        self._settings.setValue("on_top", on_top)
        for window in (self.main, self.bar):
            window.set_on_top(on_top)

    def save_geometry(self) -> None:
        for window in (self.main, self.bar):
            window.save_geometry()

    def _escape_bar(self) -> None:
        if self._controller.state in RUNNING:
            self._controller.stop()
        else:
            self.bar.hide()

    # ---------- abas ----------

    def open_tab(self, index: int) -> bool:
        if self._compact:
            self._set_compact(False)
        self.show()
        return self.main.select(index)

    def toggle_talk(self) -> None:
        """Inicia ou encerra a conversa a partir da bandeja, com a aba dela à vista."""
        if self._controller.state in RUNNING:
            self._controller.stop()
        elif self._compact or self.open_tab(TALK):
            self.show()
            self._controller.start()

    def _may_open(self, index: int) -> bool:
        """Leitura e conversa não dividem o microfone nem a IA: sair da fala encerra a sessão."""
        if self.history.editing:
            self._warn("Salve ou cancele a edição antes de trocar de aba.")
            return False
        if index != READING or self._controller.state not in RUNNING:
            return True
        dialog = ConfirmDialog(
            self.main,
            "Sair da conversa?",
            "A sessão de fala será encerrada e salva no histórico.",
            accept="Encerrar e ler",
            reject="Continuar falando",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        self._controller.stop()  # sem efeito se a sessão já tiver terminado
        return True

    # ---------- atualização ----------

    def _show_update(self) -> None:
        button = self.main.update_button
        button.set_action("Atualizar")
        button.setToolTip(f"Baixa e instala a versão {self._updater.version}")
        button.setEnabled(not self._updater.busy)
        button.setVisible(bool(self._updater.version) and self._controller.state is State.IDLE)

    def _on_update_progress(self, message: str) -> None:
        self.main.update_button.set_action(message)
        self.main.update_button.setEnabled(False)

    def _install_update(self) -> None:
        """Só reinicia o app quando não há nada em andamento; senão, o botão continua disponível."""
        self._show_update()
        if self._controller.state is not State.IDLE:
            return
        if self._controller.reviewing or self.history.editing or self.reading.importing or self._importing():
            self._warn("Termine o que está em andamento para atualizar.")
            return
        try:
            self._updater.install()
        except OSError:
            self._warn("Não foi possível abrir a atualização. Tente de novo.")
            return
        QApplication.exit(0)
