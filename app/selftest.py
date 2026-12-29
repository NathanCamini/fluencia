"""Fluencia.exe --self-test PASTA -> confere o programa empacotado e grava um relatório.

Usado na geração do instalador. A pasta deve conter speech.wav (16 kHz, mono, 16 bits).
"""

import time
import traceback
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .audio import FRAME, Segmenter
from .controller import State


def schedule(controller, shell, history, tray, folder: str) -> None:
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
            lines.append("OK")
        except Exception:
            lines.append(traceback.format_exc())
        (target / "report.txt").write_text("\n".join(lines), encoding="utf-8")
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
