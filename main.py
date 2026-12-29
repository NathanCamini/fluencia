import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from app.config import DATA_DIR, load_config

# pythonw.exe não tem console: sem isto, bibliotecas que escrevem em stderr falham.
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

from PySide6.QtCore import QLockFile, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.controller import Controller  # noqa: E402
from app.db import Database  # noqa: E402
from app.hotkey import GlobalHotkey  # noqa: E402
from app.ui import STYLE, HistoryWindow, Shell, Tray, WindowMover  # noqa: E402


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            RotatingFileHandler(DATA_DIR / "app.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
        ],
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Fluência")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

    lock = QLockFile(str(DATA_DIR / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "Fluência", "O Fluência já está aberto na bandeja do sistema.")
        return 0

    cfg = load_config()
    if problem := cfg.problem():
        QMessageBox.warning(None, "Fluência", f"{problem}\n\nDepois, abra o Fluência novamente.")
        return 1

    settings = QSettings(str(DATA_DIR / "settings.ini"), QSettings.Format.IniFormat)
    controller = Controller(cfg, Database(DATA_DIR / "history.db"))
    history = HistoryWindow(controller, settings)
    shell = Shell(controller, settings, history)
    tray = Tray(controller, shell, history, cfg.hotkey)
    WindowMover(app)  # pertence ao app, que o mantém ativo
    hotkey = GlobalHotkey()
    hotkey.pressed.connect(shell.toggle_visible)
    hotkey.failed.connect(tray.warn)
    if "--self-test" in sys.argv:
        from app.selftest import schedule

        schedule(controller, shell, history, tray, sys.argv[sys.argv.index("--self-test") + 1])
    app.aboutToQuit.connect(shell.save_geometry)
    app.aboutToQuit.connect(history.save_geometry)
    app.aboutToQuit.connect(controller.shutdown)
    tray.show()
    hotkey.start(cfg.hotkey)
    shell.window.show()
    return app.exec()


if __name__ == "__main__":
    code = main()
    logging.shutdown()
    os._exit(code)  # não espera chamadas de rede ou de transcrição em andamento
