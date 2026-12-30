"""python telas.py PASTA -> abre o app sem tela, sem áudio e com uma IA falsa, passa pelas abas e salva imagens.

Roda no Linux, em poucos segundos. Serve para conferir uma mudança antes do teste completo, que é no Windows.
"""

import os
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
folder = Path(sys.argv[1] if len(sys.argv) > 1 else "telas").resolve()
folder.mkdir(parents=True, exist_ok=True)
data = tempfile.mkdtemp()
os.environ |= {
    "LOCALAPPDATA": data,
    "NO_PROXY": "127.0.0.1",
    "OLLAMA_URL": "http://127.0.0.1:11599",
    "BOOK_MODEL": "gemma4:e2b-it-qat",
    "QTWEBENGINE_DISABLE_SANDBOX": "1",
}
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path[:0] = [str(ROOT), str(ROOT / "packaging/test")]
sys.modules["sounddevice"] = types.SimpleNamespace(RawInputStream=None, PortAudioError=OSError)

import fake_ollama  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QFont, QPainter, QPdfWriter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.stt as stt  # noqa: E402

silent = types.SimpleNamespace(supported_languages=["en", "pt"], transcribe=lambda *a, **k: (iter([]), None))
stt.WhisperModel = lambda *a, **k: silent

from app.ai import AI  # noqa: E402
from app.cards.controller import CardsController  # noqa: E402
from app.config import load_config  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.db import Database  # noqa: E402
from app.reading.controller import ReadingController  # noqa: E402
from app.ui.cards.view import register_scheme  # noqa: E402
from app.ui.pages import PagesDialog  # noqa: E402
from app.ui.shell import Shell  # noqa: E402
from app.ui.theme import STYLE  # noqa: E402
from app.updater import Updater  # noqa: E402

fake_ollama.serve(11599)
QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
register_scheme()
app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(STYLE)
db = Database(Path(data) / "teste.db")
ai = AI(load_config())
settings = QSettings(f"{data}/teste.ini", QSettings.Format.IniFormat)
controller, reading, cards = Controller(ai, db), ReadingController(ai, db), CardsController(ai, db, settings)
shell = Shell(controller, reading, cards, settings, Updater(), print)


def wait(condition, seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not condition():
        app.processEvents()
        time.sleep(0.005)
        assert time.monotonic() < end, "o app não respondeu a tempo"


def picture(name: str) -> None:
    end = time.monotonic() + 0.3
    wait(lambda: time.monotonic() > end)
    assert shell.main.grab().save(str(folder / f"{name}.png"))


session = db.create_session("Férias na praia", "en", "inglês")
db.add_utterance(session, "Last summer I have went to the beach with my family.")
db.end_session(session)
reading.set_translating(
    db.add_book("The Long Road", "en", [["He had given up hope of finding his way."], ["It was late."]], False), True
)
deck = cards.store.deck_named("Inglês")
cards.store.add_note(deck, "to call it a day", "encerrar por hoje", ["expressão"])

ai.prepare()
shell.show()
wait(lambda: ai.ready)
wait(lambda: all(book["translated"] == book["total"] for book in reading.books()))
for index, name in enumerate(("conversa", "leitura", "historico", "cartoes")):
    shell.open_tab(index)
    picture(name)
shell.cards.open_study(deck)
shell.cards.study.advance()
picture("estudo")
shell.cards.open_browser(None)
picture("navegador")
shell.open_tab(1)
shell.reading.open_book(reading.books()[0]["id"])
wait(lambda: reading.translation and reading.analysis)
picture("leitor")
book = Path(data) / "livro.pdf"
writer = QPdfWriter(str(book))
painter = QPainter(writer)
painter.setFont(QFont("Times", 22))
for page in range(9):
    if page:
        writer.newPage()
    painter.drawText(1200, 2400, "Capa" if page == 0 else f"Texto da página {page + 1}.")
painter.end()
dialog = PagesDialog(shell.main, book, 9)
dialog.show()
wait(lambda: dialog.list.item(8).data(Qt.ItemDataRole.DecorationRole))
dialog.list.itemClicked.emit(dialog.list.item(0))
assert dialog.grab().save(str(folder / "paginas.png"))
print("OK:", ", ".join(sorted(path.name for path in folder.glob("*.png"))))
sys.stdout.flush()
os._exit(0)
