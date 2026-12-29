import subprocess

from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ..config import ENV_FILE
from ..controller import Controller, State
from ..hotkey import display
from ..updater import Updater
from ..version import VERSION
from .shell import Shell
from .theme import DOT_COLOR, WAITING
from .widgets import dot_icon


class Tray(QSystemTrayIcon):
    def __init__(self, controller: Controller, shell: Shell, hotkey: str, updater: Updater):
        super().__init__(dot_icon(WAITING))
        self._shell = shell
        self._menu = QMenu()
        self._toggle = self._menu.addAction("Iniciar conversa", shell.toggle_talk)
        self._pause = self._menu.addAction("Pausar", controller.toggle_pause)
        shortcut = f"\t{display(hotkey)}" if hotkey else ""
        self._menu.addAction(f"Mostrar ou ocultar{shortcut}", shell.toggle_visible)
        self._menu.addSeparator()
        for i, page in enumerate(shell.main.pages):
            self._menu.addAction(page.TITLE, lambda i=i: shell.open_tab(i))
        self._menu.addSeparator()
        on_top = self._menu.addAction("Sempre visível")
        on_top.setCheckable(True)
        on_top.setChecked(shell.on_top)
        on_top.toggled.connect(shell.set_on_top)
        self._menu.addAction("Configurações", lambda: subprocess.Popen(["notepad.exe", str(ENV_FILE)]))
        self._update = self._menu.addAction("Procurar atualização", lambda: updater.check(asked=True))
        self._update.setVisible(updater.supported())
        updater.found.connect(lambda version: self._offer(updater, version))
        updater.current.connect(lambda: self.warn(f"Você já tem a versão mais recente ({VERSION})."))
        updater.failed.connect(self.warn)
        self._menu.addSeparator()
        # exit, e não quit: quit pergunta às janelas, que recusam fechar para continuar na bandeja
        self.quit_action = self._menu.addAction("Sair", lambda: QApplication.exit(0))
        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)
        controller.state_changed.connect(self._on_state)
        self._on_state(controller.state, "Preparando o modelo de voz…")

    def _offer(self, updater: Updater, version: str) -> None:
        self._update.setText(f"Atualizar para a versão {version}")
        self._update.triggered.disconnect()
        self._update.triggered.connect(updater.download)
        self.warn(f"A versão {version} está disponível. Clique em Atualizar na janela do Fluencia.")

    def warn(self, message: str) -> None:
        self.showMessage("Fluencia", message, self.icon(), 10_000)

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._shell.toggle_visible()

    def _on_state(self, state: State, message: str) -> None:
        self.setIcon(dot_icon(DOT_COLOR[state]))
        self.setToolTip(f"Fluencia – {message}"[:120])
        idle = state in (State.IDLE, State.LOADING)
        self._toggle.setText("Iniciar conversa" if idle else "Encerrar conversa")
        self._toggle.setEnabled(state not in (State.LOADING, State.STOPPING))
        self._pause.setText("Continuar" if state is State.PAUSED else "Pausar")
        self._pause.setVisible(state in (State.LIVE, State.PAUSED))
