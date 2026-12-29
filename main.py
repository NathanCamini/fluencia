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
from app.updater import RELEASE_API, Updater  # noqa: E402
from app.version import VERSION  # noqa: E402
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
    testing = "--self-test" in sys.argv
    updater = Updater(os.environ.get("FLUENCIA_TEST_UPDATE_API", RELEASE_API) if testing else RELEASE_API)
    shell = Shell(controller, settings, history, updater)
    tray = Tray(controller, shell, history, cfg.hotkey, updater)
    WindowMover(app)  # pertence ao app, que o mantém ativo
    hotkey = GlobalHotkey()
    hotkey.pressed.connect(shell.toggle_visible)
    hotkey.failed.connect(tray.warn)
    if testing:
        from app.selftest import schedule

        schedule(controller, shell, history, tray, updater, sys.argv[sys.argv.index("--self-test") + 1])
    app.aboutToQuit.connect(shell.save_geometry)
    app.aboutToQuit.connect(history.save_geometry)
    app.aboutToQuit.connect(controller.shutdown)
    tray.show()
    if updater.supported() and not testing:
        updater.start()
        previous = settings.value("version", "", str)
        settings.setValue("version", VERSION)
        if previous and previous != VERSION:
            tray.warn(f"Fluência atualizado para a versão {VERSION}.")
    hotkey.start(cfg.hotkey)
    shell.window.show()
    return app.exec()


if __name__ == "__main__":
    code = main()
    logging.shutdown()
    os._exit(code)  # não espera chamadas de rede ou de transcrição em andamento
