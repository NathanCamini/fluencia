"""Fluencia.exe --self-test PASTA -> confere o programa empacotado e grava um relatório.

Usado na geração do instalador. A pasta deve conter speech.wav (16 kHz, mono, 16 bits) e
book.pdf, e OLLAMA_URL deve apontar para um Ollama simulado.
"""

import ctypes
import faulthandler
import os
import threading
import time
import traceback
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEventLoop, QPoint, QTimer
from PySide6.QtWidgets import QApplication

from .audio import FRAME, Segmenter
from .controller import State
from .ui.shell import HISTORY, READING, TALK


def schedule(controller, reading, shell, tray, updater, folder: str) -> None:
    target = Path(folder)
    started = time.monotonic()
    opened = datetime.now()
    # Se algo travar, registra onde e encerra.
    stuck = open(target / "stuck.txt", "w", encoding="utf-8")
    faulthandler.dump_traceback_later(100, exit=True, file=stuck)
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
    _wait(lambda: all(book["translated"] == book["total"] for book in reading.books()))
    marks = [mark.text for mark in reading.marks()]
    assert marks, "nenhuma expressão marcada"
    text = reading.text
    shell.reading.show_library()
    return [f"leitura: {text!r}, {reading.books()[0]['total']} frases traduzidas, expressões {marks}"]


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
    for index, name in ((TALK, "conversa"), (HISTORY, "historico")):
        assert shell.open_tab(index)
        QApplication.processEvents()
        assert shell.main.grab().save(str(target / f"{name}.png"))
    screen = QApplication.primaryScreen()
    return [f"tela: {screen.size().width()}x{screen.size().height()} escala {screen.devicePixelRatio()}"]


def _interaction(controller, shell) -> list[str]:
    """Mouse e teclado de verdade: arrastar, clicar nas abas, confirmar a saída da fala e atalho global."""
    user32 = ctypes.windll.user32
    window = shell.main
    results = []

    def perform(action) -> None:
        """Roda a ação em outra thread, com a interface respondendo."""
        loop = QEventLoop()
        thread = threading.Thread(target=action, daemon=True)
        thread.start()
        poll = QTimer(interval=50)
        poll.timeout.connect(lambda: thread.is_alive() or QTimer.singleShot(400, loop.quit))
        poll.start()
        loop.exec()
        poll.stop()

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

    def press(*keys: int) -> None:
        for key in keys:
            user32.keybd_event(key, 0, 0, 0)
        time.sleep(0.1)
        for key in reversed(keys):
            user32.keybd_event(key, 0, 2, 0)
        time.sleep(0.4)

    def center(widget) -> QPoint:
        return widget.mapToGlobal(widget.rect().center())

    def click(widget) -> None:
        point = center(widget)
        perform(lambda: mouse(point, point))

    def dragged(widget, name: str) -> None:
        before, start, tab = window.pos(), center(widget), window.index
        perform(lambda: mouse(start, start + QPoint(-40, 30)))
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
            import base64
            from PySide6.QtCore import QBuffer, QPoint as QP
            n = shell.__dict__.setdefault("n", 0); shell.n += 1
            b = getattr(dialog, button); p = center(b)
            class PT(ctypes.Structure): _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            user32.WindowFromPoint.argtypes = [PT]; user32.WindowFromPoint.restype = ctypes.c_void_p
            info = f"n{n} {button} dlg={dialog.geometry().getRect()} btn={p.toTuple()} vis={dialog.isVisible()} dlgid={int(dialog.winId())} mainid={int(window.winId())} hit={user32.WindowFromPoint(PT(p.x(), p.y()))} fg={user32.GetForegroundWindow()} under={type(QApplication.widgetAt(p)).__name__} main={window.geometry().getRect()}\n"
            with open(r"test\dbg.txt", "a") as f: f.write(info)
            if n == 1:
                buf = QBuffer(); buf.open(QBuffer.OpenModeFlag.WriteOnly); QApplication.primaryScreen().grabWindow(0).save(buf, "JPG", 60)
                with open(r"test\dbg.txt", "a") as f: f.write("IMG dlg " + base64.b64encode(bytes(buf.data())).decode() + "\n")
            if n > 6: watch.stop()
            point = center(getattr(dialog, button))
            threading.Thread(target=mouse, args=(point, point), daemon=True).start()

        watch = QTimer(interval=1500)
        watch.timeout.connect(answer)
        watch.start()
        click(window.tabs[READING])
        _wait(lambda: QApplication.activeModalWidget() is None, 20)
        assert window.index == expected, f"{button}: abriu a aba {window.index}"
    controller.state, controller.stop = State.IDLE, original
    assert stopped == [True], "a conversa não foi encerrada"
    results.append("confirmação ao sair da conversa: ok")

    hotkey = (0x11, 0x12, 0x20)
    perform(lambda: press(*hotkey))
    assert not window.isVisible(), "o atalho não escondeu"
    perform(lambda: press(*hotkey))
    assert window.isVisible() and window.isActiveWindow(), "o atalho não trouxe a janela de volta"
    results.append("atalho global: ok")
    return results
