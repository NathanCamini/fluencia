import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from app.config import DATA_DIR, load_config

# pythonw.exe não tem console: sem isto, bibliotecas que escrevem em stderr falham.
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

from PySide6.QtCore import QLockFile, QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.ai import AI  # noqa: E402
from app.cards.controller import CardsController  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.db import Database  # noqa: E402
from app.hotkey import GlobalHotkey  # noqa: E402
from app.reading.controller import ReadingController  # noqa: E402
from app.ui.cards.view import register_scheme  # noqa: E402
from app.ui.shell import Shell  # noqa: E402
from app.ui.theme import STYLE  # noqa: E402
from app.ui.tray import Tray  # noqa: E402
from app.updater import RELEASE_API, Updater  # noqa: E402
from app.version import VERSION  # noqa: E402


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            RotatingFileHandler(DATA_DIR / "app.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
        ],
    )

    # O motor que mostra os cartões importados pede estes dois ajustes antes do QApplication.
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    register_scheme()
    app = QApplication(sys.argv)
    app.setApplicationName("Fluencia")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

    lock = QLockFile(str(DATA_DIR / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(2000):  # depois de uma atualização, o anterior pode estar terminando de fechar
        QMessageBox.information(None, "Fluencia", "O Fluencia já está aberto na bandeja do sistema.")
        return 0

    cfg = load_config()
    if problem := cfg.problem():
        QMessageBox.warning(None, "Fluencia", f"{problem}\n\nDepois, abra o Fluencia novamente.")
        return 1

    settings = QSettings(str(DATA_DIR / "settings.ini"), QSettings.Format.IniFormat)
    db = Database(DATA_DIR / "history.db")
    ai = AI(cfg)
    controller = Controller(ai, db)
    reading = ReadingController(ai, db)
    cards = CardsController(ai, db, settings)
    testing = "--self-test" in sys.argv
    updater = Updater(os.environ.get("FLUENCIA_TEST_UPDATE_API", RELEASE_API) if testing else RELEASE_API)
    shell = Shell(controller, reading, cards, settings, updater, lambda message: tray.warn(message))
    tray = Tray(controller, shell, cfg.hotkey, updater)
    hotkey = GlobalHotkey()
    hotkey.pressed.connect(shell.toggle_visible)
    hotkey.failed.connect(tray.warn)
    if testing:
        from app.selftest import schedule

        schedule(controller, reading, shell, tray, updater, sys.argv[sys.argv.index("--self-test") + 1])
    app.aboutToQuit.connect(shell.save_geometry)
    app.aboutToQuit.connect(controller.shutdown)
    app.aboutToQuit.connect(db.close)
    tray.show()
    ai.prepare()
    if updater.supported() and not testing:
        updater.start()
        previous = settings.value("version", "", str)
        settings.setValue("version", VERSION)
        if previous and previous != VERSION:
            tray.warn(f"Fluencia atualizado para a versão {VERSION}.")
    hotkey.start(cfg.hotkey)
    shell.window.show()
    code = app.exec()
    lock.unlock()
    # Sai daqui mesmo: não espera chamadas de rede ou de transcrição em andamento, nem o motor de páginas,
    # que leva vários segundos para se desmontar.
    logging.shutdown()
    os._exit(code)


if __name__ == "__main__":
    sys.exit(main())
