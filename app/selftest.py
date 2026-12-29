"""Fluencia.exe --self-test PASTA -> confere o programa empacotado e grava um relatório.

Usado na geração do instalador. A pasta deve conter speech.wav (16 kHz, mono, 16 bits).
"""

import ctypes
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


def schedule(controller, shell, history, tray, updater, folder: str) -> None:
    target = Path(folder)
    started = time.monotonic()
    opened = datetime.now()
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
            lines += _screens(controller, shell, history, target)
            lines += _interaction(shell, history)
            lines.append("OK")
        except Exception:
            lines.append(traceback.format_exc())
        (target / "report.txt").write_text("\n".join(lines), encoding="utf-8")
        if "FLUENCIA_TEST_UPDATE_API" in os.environ:
            history.hide()
            updater.found.connect(lambda _: shell.palette.update_button.click())
            updater.failed.connect(lambda message: (target / "update-error.txt").write_text(message, "utf-8"))
            updater.check(asked=True)
            return
        tray.quit_action.trigger()  # confere também se "Sair" encerra o programa

    timer.timeout.connect(step)
    timer.start()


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


def _screens(controller, shell, history, target: Path) -> list[str]:
    db = controller.db
    session = db.create_session("Férias na praia", "en", "inglês")
    db.add_utterance(session, "Last summer I have went to the beach.")
    db.end_session(session)
    db.save_feedback(
        session,
        "## Visão geral\nBoa narrativa.\n\n## Erros a corrigir\nLast summer ~~I have went~~ **I went**\n\n"
        "Com tempo definido, use o passado simples.",
    )
    shell._on_transcript(["Last summer I went to the beach."], "Every morning we walked to the market and")
    shell._on_suggestions(["bought fresh fruit.", "After that, we went swimming.", "What I liked most was…"])
    history.open()
    if not shell.window.isVisible():
        shell.window.show()
    QApplication.processEvents()
    assert shell.palette.grab().save(str(target / "janela.png"))
    assert history.grab().save(str(target / "historico.png"))
    screen = QApplication.primaryScreen()
    screen.grabWindow(0).save(str(target / "tela.png"))
    return [f"tela: {screen.size().width()}x{screen.size().height()} escala {screen.devicePixelRatio()}"]


def _interaction(shell, history) -> list[str]:
    """Mouse e teclado de verdade: arrastar por um botão, ordem das janelas e atalho global."""
    user32 = ctypes.windll.user32
    palette = shell.palette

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
                user32.SetCursorPos(
                    start.x() + (end.x() - start.x()) * i // 10, start.y() + (end.y() - start.y()) * i // 10
                )
            time.sleep(0.04)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.2)

    def press(*keys: int) -> None:
        for key in keys:
            user32.keybd_event(key, 0, 0, 0)
        time.sleep(0.1)
        for key in reversed(keys):
            user32.keybd_event(key, 0, 2, 0)
        time.sleep(0.4)

    def center(widget) -> QPoint:
        return widget.mapToGlobal(widget.rect().center())

    def above(first, second) -> bool:
        handle = user32.GetTopWindow(None)
        while handle:
            if handle in (int(first.winId()), int(second.winId())):
                return handle == int(first.winId())
            handle = user32.GetWindow(ctypes.c_void_p(handle), 2)
        return False

    user32.GetTopWindow.restype = user32.GetWindow.restype = ctypes.c_void_p
    results = []

    def dragged(window, widget, name: str) -> None:
        before, start = window.pos(), center(widget)
        perform(lambda: mouse(start, start + QPoint(-40, 30)))
        moved = window.pos() - before
        assert abs(moved.x() + 40) < 15 and abs(moved.y() - 30) < 15, f"{name}: moveu {moved.toTuple()}"
        results.append(f"arrastar por {name}: ok")

    history.hide()
    palette.move(150, 60)
    dragged(palette, palette.history, "um botão")
    assert not history.isVisible(), "arrastar o botão contou como clique"
    dragged(palette, palette.rows[1], "uma sugestão")
    dragged(palette, palette.speech.viewport(), "a fala")

    point = center(palette.history)
    perform(lambda: mouse(point, point))
    assert history.isVisible() and above(history, palette), "o histórico não abriu na frente"
    history.move(20, 230)
    palette.move(150, 0)
    dragged(history, history._detail.viewport(), "a avaliação")
    dragged(history, history._list.viewport(), "a lista")
    history.move(20, 230)
    point = palette.mapToGlobal(QPoint(300, 45))
    perform(lambda: mouse(point, point))
    assert palette.isActiveWindow(), "o clique não ativou a janela principal"
    assert above(history, palette), "o histórico foi para trás"
    results.append("histórico na frente: ok")

    hotkey = (0x11, 0x12, 0x20)
    perform(lambda: press(*hotkey))
    assert not palette.isVisible() and not history.isVisible(), "o atalho não escondeu"
    perform(lambda: press(*hotkey))
    assert palette.isVisible() and palette.isActiveWindow(), "o atalho não trouxe a janela de volta"
    results.append("atalho global: ok")
    return results
