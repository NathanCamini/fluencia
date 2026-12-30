"""Fluencia.exe --self-test PASTA -> confere o programa empacotado e grava um relatório.

Usado na geração do instalador. A pasta deve conter speech.wav (16 kHz, mono, 16 bits), book.pdf e
baralho.apkg, e OLLAMA_URL deve apontar para um Ollama simulado.
"""

import ctypes
import faulthandler
import os
import shutil
import threading
import time
import traceback
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtWidgets import QApplication

from .audio import FRAME, Segmenter
from .cards import media
from .controller import State
from .ui.pages import PagesDialog
from .ui.shell import CARDS, HISTORY, READING, TALK


def schedule(controller, reading, shell, tray, updater, folder: str) -> None:
    target = Path(folder)
    started = time.monotonic()
    opened = datetime.now()
    # Se algo travar, registra onde e encerra.
    stuck = open(target / "stuck.txt", "w", encoding="utf-8")
    faulthandler.dump_traceback_later(300, exit=True, file=stuck)
    timer = QTimer(controller, interval=500)

    def step() -> None:
        failed = time.monotonic() - started > 600
        if controller.state is State.LOADING and not failed:
            return
        timer.stop()
        lines = [f"janela pronta às {opened:%H:%M:%S.%f}"[:-4]]
        lines += [f"estado: {controller.state.name} | {controller.last_message}"]
        try:
            assert not failed, "tempo esgotado"
            lines += _speech(controller, target / "speech.wav")
            lines += _reading(reading, shell, target)
            lines += _cards(reading, shell, target)
            lines += _imported(shell, target)
            lines += _screens(controller, shell, target)
            lines += _interaction(controller, shell)
            lines.append("OK")
        except Exception:
            lines.append(traceback.format_exc())
        faulthandler.cancel_dump_traceback_later()
        (target / "report.txt").write_text("\n".join(lines), encoding="utf-8")
        if "FLUENCIA_TEST_UPDATE_API" in os.environ:
            shell.open_tab(TALK)
            updater.found.connect(lambda _: shell.main.update_button.click())
            updater.failed.connect(lambda message: (target / "update-error.txt").write_text(message, "utf-8"))
            updater.check(asked=True)
            return
        tray.quit_action.trigger()  # confere também se "Sair" encerra o programa

    timer.timeout.connect(step)
    timer.start()


def _wait(condition, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "tempo esgotado na leitura"
        QApplication.processEvents()
        time.sleep(0.01)


def _reading(reading, shell, target: Path) -> list[str]:
    """Importa um PDF, traduz o livro e abre uma frase com o Ollama simulado do teste."""
    assert shell.open_tab(READING)
    results: list[tuple[int, str]] = []
    reading.imported.connect(lambda book_id, error: results.append((book_id, error)))

    def choose_pages() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, PagesDialog) and dialog.list.item(1).data(Qt.ItemDataRole.DecorationRole):
            watch.stop()
            assert dialog.grab().save(str(target / "paginas.png"))
            dialog.accept_button.click()

    watch = QTimer(interval=200)
    watch.timeout.connect(choose_pages)
    watch.start()
    shell.reading.library.import_file(target / "book.pdf")
    _wait(lambda: results)
    assert not results[0][1], results[0][1]
    shell.reading.open_book(results[0][0])
    reading.go(1)
    _wait(lambda: reading.translation and reading.analysis)
    shell.reading.reader.toggle_translation()
    shell.reading.reader.toggle_tips()
    QApplication.processEvents()
    assert shell.main.grab().save(str(target / "leitura.png"))
    marks = [mark.text for mark in reading.marks()]
    assert marks, "nenhuma expressão marcada"
    text = reading.text
    shell.reading.show_library()  # com o leitor aberto, a tradução do livro espera
    _wait(lambda: all(book["translated"] == book["total"] for book in reading.books()))
    return [f"leitura: {text!r}, {reading.books()[0]['total']} frases traduzidas, expressões {marks}"]


def _perform(action) -> None:
    """Roda a ação em outra thread, com a interface respondendo."""
    loop = QEventLoop()
    thread = threading.Thread(target=action, daemon=True)
    thread.start()
    poll = QTimer(interval=50)
    poll.timeout.connect(lambda: thread.is_alive() or QTimer.singleShot(400, loop.quit))
    poll.start()
    loop.exec()
    poll.stop()


def _press(*keys: int) -> None:
    user32 = ctypes.windll.user32
    for key in keys:
        user32.keybd_event(key, 0, 0, 0)
    time.sleep(0.1)
    for key in reversed(keys):
        user32.keybd_event(key, 0, 2, 0)
    time.sleep(0.4)


def _cards(reading, shell, target: Path) -> list[str]:
    """Pelo teclado: cria um cartão a partir da leitura, estuda e exporta para o Anki."""
    control, enter, space = 0x11, 0x0D, 0x20
    cards = shell.cards._cards
    shell.open_tab(READING)
    shell.reading.open_book(reading.books()[0]["id"])
    reading.go(1)
    _wait(lambda: reading.translation and reading.analysis)
    pictures = []

    def confirm() -> None:
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            watch.stop()
            pictures.append(dialog.grab())
            threading.Thread(target=_press, args=(control, enter), daemon=True).start()

    watch = QTimer(interval=600)
    watch.timeout.connect(confirm)
    watch.start()
    _perform(lambda: _press(ord("A")))
    assert pictures, "a janela do cartão não abriu"
    pictures[0].save(str(target / "cartao.png"))
    found = cards.store.search("")
    assert len(found) == 1 and found[0]["front"] == reading.text, "o cartão não foi criado"
    shell.reading.show_library()

    _perform(lambda: _press(control, ord("4")))
    assert shell.main.index == CARDS
    cards.store.add_note(found[0]["deck_id"], "crème & \"brûlée\"", "**doce**\nfrancês", ["série"], "reversed")
    shell.cards.decks.reload()
    assert shell.main.grab().save(str(target / "baralhos.png"))
    _perform(lambda: _press(enter))
    study = shell.cards.study
    assert study.isVisible() and study.card is not None, "o estudo não abriu"
    _perform(lambda: _press(space))
    assert study.revealed
    assert shell.main.grab().save(str(target / "estudo.png"))
    delays = [button.delay for button in study.buttons.values()]
    first = study.card["id"]
    _perform(lambda: _press(ord("4")))
    assert cards.store.card(first)["kind"] == 2, "a resposta não foi registrada"
    _perform(lambda: _press(0x1B))

    exported: list[tuple[str, Path | None]] = []
    cards.exported.connect(lambda message, path: exported.append((message, path)))
    for number, kind in enumerate(("apkg", "csv", "anki"), 1):
        shell.cards.decks.export(kind)
        _wait(lambda number=number: len(exported) == number)
        path = exported[-1][1]
        assert (path is not None) == (kind != "anki"), exported[-1][0]
        if path is not None:
            shutil.move(path, target / f"cartoes.{kind}")
    cards.store.delete_deck(found[0]["deck_id"])
    cards.changed.emit()
    return [f"cartões: intervalos {delays}, {', '.join(message for message, _ in exported)}"]


def _imported(shell, target: Path) -> list[str]:
    """Importa um pacote moderno do Anki, estuda um cartão com som e imagem e exporta de volta."""
    from .cards.player import decode
    from .ui.cards.importing import ImportDialog

    page, cards = shell.cards, shell.cards._cards
    store, study = cards.store, page.study
    dialog = ImportDialog(shell.main, cards, target / "baralho.apkg")
    dialog.show()
    _wait(lambda: dialog._page is dialog._review or dialog.status.text())
    assert dialog._page is dialog._review, dialog.status.text()
    assert dialog.grab().save(str(target / "importar.png"))
    dialog.accept_button.click()
    _wait(lambda: dialog.report or dialog.status.text())
    assert dialog.report, dialog.status.text()
    report = dialog.report
    dialog.reject()
    assert (report.added, report.cards, report.media_new) == (7, 8, 7), report

    lengths = []
    for suffix in ("mp3", "ogg", "opus", "flac", "m4a", "wav"):
        blocks = list(decode(media.path_of(f"sun.{suffix}"), 44100))
        lengths.append(f"{suffix} {sum(map(len, blocks)) / 44100:.2f} s")

    def loaded() -> None:
        _wait(lambda: not study.view._web.page().isLoading())
        until = time.monotonic() + 1.5
        _wait(lambda: time.monotonic() > until)

    def script(code: str):
        found: list = []
        study.view._web.page().runJavaScript(code, 0, found.append)
        _wait(lambda: found)
        return found[0]

    shell.open_tab(CARDS)
    page.show_decks()
    page.decks._select(store.deck_named("Importado::Natureza"))
    _perform(lambda: _press(0x0D))
    loaded()
    assert study.view.has_sound, "o cartão veio sem som"
    where = f"ativa {shell.main.isActiveWindow()}, foco {QApplication.focusWidget()}"
    _perform(lambda: _press(0x20))
    loaded()
    assert study.revealed, f"{where}; a barra de espaço não chegou ao estudo"
    text = " ".join(script("document.body.innerText").split())
    assert "sun" in text and "sol" in text, text
    assert script("document.images[0].naturalWidth") == 320, "a imagem não abriu"

    # O que aparece de fato na tela, já composto pelo Windows
    box = script("(r => `${r.x + r.width / 2} ${r.y + r.height / 2}`)(document.images[0].getBoundingClientRect())")
    web = study.view._web
    screen = QApplication.primaryScreen()
    picture = screen.grabWindow(0)
    picture.save(str(target / "tela.png"))
    ratio = picture.devicePixelRatio()

    def color(point: QPoint) -> str:
        return picture.toImage().pixelColor(int(point.x() * ratio), int(point.y() * ratio)).name()

    seen = color(web.mapToGlobal(QPointF(*map(float, box.split()))).toPoint())
    around = color(web.mapToGlobal(QPoint(12, web.height() - 12)))
    assert seen == "#ffd166" and around == "#202020", f"cores na tela: imagem {seen}, fundo {around}"

    before = shell.main.pos()
    grip = web.mapToGlobal(QPoint(30, web.height() - 40)) * ratio
    _perform(lambda: _drag((int(grip.x()), int(grip.y())), (int(grip.x()) + 60, int(grip.y()) + 30)))
    moved = shell.main.pos() - before
    assert moved.manhattanLength() > 20, f"arrastar pelo cartão não moveu a janela: {moved}"
    shell.main.move(before)

    _perform(lambda: _drag((int(grip.x()), int(grip.y())), (int(grip.x()), int(grip.y()))))  # um clique simples
    answered = study.card["id"]
    _perform(lambda: _press(ord("3")))
    assert study.card["id"] != answered, "depois de clicar no cartão, o teclado parou de responder"
    page.show_decks()
    page.decks._select(store.deck_named("Importado"))
    messages: list = []
    cards.exported.connect(lambda message, path: messages.append((message, path)))
    page.decks.export("apkg")
    _wait(lambda: messages)
    assert messages[0][1], messages[0][0]
    shutil.move(messages[0][1], target / "importado.apkg")
    store.delete_deck(store.deck_named("Importado"))
    cards.clean_media()
    _wait(lambda: not list(media.FOLDER.iterdir()))
    page.decks.reload()
    return [f"importação: {report.added} notas, {report.cards} cartões, {text!r}, imagem {seen}, {', '.join(lengths)}"]


def _drag(start: tuple[int, int], end: tuple[int, int]) -> None:
    """Arrasto com o mouse de verdade, em pontos da tela."""
    user32 = ctypes.windll.user32
    user32.SetCursorPos(*start)
    time.sleep(0.1)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.1)
    for step in range(1, 13):
        user32.SetCursorPos(*(a + (b - a) * step // 12 for a, b in zip(start, end)))
        time.sleep(0.03)
    time.sleep(0.2)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.2)


def _speech(controller, path: Path) -> list[str]:
    with wave.open(str(path)) as file:
        assert file.getframerate() == 16_000 and file.getnchannels() == 1
        data = file.readframes(file.getnframes()) + bytes(FRAME * 2 * 40)
    segmenter, phrases = Segmenter(600), []
    vad = controller._mic._vad
    for start in range(0, len(data) - FRAME * 2 + 1, FRAME * 2):
        frame = data[start : start + FRAME * 2]
        if (audio := segmenter.push(frame, vad(frame))) is not None:
            phrases.append(audio)
    assert phrases, "o VAD não encontrou fala"
    lines = [f"frases: {[round(len(p) / 16_000, 1) for p in phrases]} s"]
    for name, engine, draft in (
        ("final", controller._stt._engine, False),
        ("prévia", controller._stt._live, True),
    ):
        begin = time.perf_counter()
        text = engine.transcribe(np.concatenate(phrases), "en", draft=draft)
        lines.append(f"{name}: {text!r} em {time.perf_counter() - begin:.1f} s")
        assert "beach" in text.lower(), f"transcrição inesperada: {text!r}"
    return lines


def _screens(controller, shell, target: Path) -> list[str]:
    db = controller.db
    session = db.create_session("Férias na praia", "en", "inglês")
    db.add_utterance(session, "Last summer I have went to the beach.")
    db.end_session(session)
    db.save_feedback(
        session,
        "## Visão geral\nBoa narrativa.\n\n## Erros a corrigir\nLast summer ~~I have went~~ **I went**\n\n"
        "Com tempo definido, use o passado simples.",
    )
    controller.transcript_changed.emit(["Last summer I went to the beach."], "Every morning we walked to")
    controller.suggestions_changed.emit(["the market.", "After that, we went swimming.", "What I liked most was…"])
    size = shell.main.size()
    for index, name in ((TALK, "conversa"), (HISTORY, "historico")):
        assert shell.open_tab(index)
        assert shell.main.size() == size, f"a janela mudou de tamanho na aba {name}"
        QApplication.processEvents()
        assert shell.main.grab().save(str(target / f"{name}.png"))
    screen = QApplication.primaryScreen()
    return [f"tela: {screen.size().width()}x{screen.size().height()} escala {screen.devicePixelRatio()}"]


def _interaction(controller, shell) -> list[str]:
    """Mouse e teclado de verdade: arrastar, clicar nas abas, confirmar a saída da fala e atalho global."""
    user32 = ctypes.windll.user32
    window = shell.main
    results = []

    def mouse(start: QPoint, end: QPoint) -> None:
        user32.SetCursorPos(start.x(), start.y())
        time.sleep(0.2)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.15)
        for i in range(1, 11):
            if start != end:
                step = (end - start) * i / 10
                user32.SetCursorPos(start.x() + step.x(), start.y() + step.y())
            time.sleep(0.04)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.3)

    def center(widget) -> QPoint:
        return widget.mapToGlobal(widget.rect().center())

    def click(widget) -> None:
        point = center(widget)
        _perform(lambda: mouse(point, point))

    def dragged(widget, name: str) -> None:
        before, start, tab = window.pos(), center(widget), window.index
        _perform(lambda: mouse(start, start + QPoint(-40, 30)))
        moved = window.pos() - before
        assert abs(moved.x() + 40) < 15 and abs(moved.y() - 30) < 15, f"{name}: moveu {moved.toTuple()}"
        assert window.index == tab, f"{name}: arrastar contou como clique"
        results.append(f"arrastar por {name}: ok")

    shell.open_tab(TALK)
    window.move(120, 40)
    dragged(window.tabs[READING], "uma aba")
    dragged(shell.talk.rows[1], "uma sugestão")
    dragged(shell.talk.speech.viewport(), "a fala")
    click(window.tabs[HISTORY])
    assert window.index == HISTORY, "o clique não abriu o histórico"
    window.move(60, 20)
    dragged(shell.history._detail.viewport(), "a avaliação")

    shell.open_tab(TALK)
    controller.state = State.LIVE  # sem microfone no servidor de testes, só o estado é simulado
    stopped = []
    controller.stop, original = lambda: stopped.append(True), controller.stop
    for button, expected in (("reject_button", TALK), ("accept_button", READING)):

        def answer(button=button) -> None:
            dialog = QApplication.activeModalWidget()
            if dialog is None:
                return
            watch.stop()
            point = center(getattr(dialog, button))
            threading.Thread(target=mouse, args=(point, point), daemon=True).start()

        watch = QTimer(interval=300)
        watch.timeout.connect(answer)
        watch.start()
        click(window.tabs[READING])
        _wait(lambda: QApplication.activeModalWidget() is None, 20)
        assert window.index == expected, f"{button}: abriu a aba {window.index}"
    controller.state, controller.stop = State.IDLE, original
    assert stopped == [True], "a conversa não foi encerrada"
    results.append("confirmação ao sair da conversa: ok")

    def above(first: int, second: int) -> bool:
        handle = user32.GetTopWindow(None)
        while handle and handle not in (first, second):
            handle = user32.GetWindow(ctypes.c_void_p(handle), 2)
        return handle == first

    user32.GetTopWindow.restype = user32.GetWindow.restype = ctypes.c_void_p
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    own, seen = int(window.winId()), []

    def choose_and_cancel() -> None:
        _press(0x11, 0x4F)  # Ctrl O
        time.sleep(3)
        chooser = user32.GetForegroundWindow()
        seen.append(chooser != own and above(chooser, own))
        _press(0x1B)

    _perform(choose_and_cancel)
    assert seen == [True], "a janela de escolher PDF não abriu na frente"
    results.append("escolher PDF na frente: ok")

    hotkey = (0x11, 0x12, 0x20)
    _perform(lambda: _press(*hotkey))
    assert not window.isVisible(), "o atalho não escondeu"
    _perform(lambda: _press(*hotkey))
    assert window.isVisible() and window.isActiveWindow(), "o atalho não trouxe a janela de volta"
    results.append("atalho global: ok")
    return results
