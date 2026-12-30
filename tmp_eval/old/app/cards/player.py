"""Toca os áudios dos cartões, em qualquer formato que o Anki aceite."""

import logging
import queue
import threading
from collections.abc import Iterator
from pathlib import Path

import av
import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)


class Player:
    """Uma lista por vez: tocar outra interrompe a atual."""

    def __init__(self) -> None:
        self._orders: queue.Queue[tuple[int, list[Path]]] = queue.Queue()
        self._current = 0
        self._thread: threading.Thread | None = None

    def play(self, files: list[Path]) -> None:
        self._current += 1
        if not files:
            return
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()
        self._orders.put((self._current, files))

    def stop(self) -> None:
        self._current += 1

    def _work(self) -> None:
        while True:
            order, files = self._orders.get()
            for file in files:
                if order != self._current:
                    break
                try:
                    self._play(file, order)
                except Exception as exc:  # arquivo inválido ou sem saída de áudio: segue para o próximo
                    log.warning("Não foi possível tocar %s: %s", file.name, exc)

    def _play(self, file: Path, order: int) -> None:
        rate = int(sd.query_devices(kind="output")["default_samplerate"])
        with sd.OutputStream(samplerate=rate, channels=2, dtype="float32") as stream:
            for block in decode(file, rate):
                if order != self._current:
                    stream.abort()
                    return
                stream.write(block)
            # Espera o que ainda está na placa de som, sem cortar o fim.
            stream.write(np.zeros((int(rate * 0.1), 2), dtype=np.float32))


def decode(file: Path, rate: int) -> Iterator[np.ndarray]:
    """Blocos curtos de áudio estéreo, em float32."""
    resampler = av.AudioResampler(format="flt", layout="stereo", rate=rate)
    with av.open(str(file)) as container:
        for frame in container.decode(audio=0):
            yield from _blocks(resampler.resample(frame))
        yield from _blocks(resampler.resample(None))


def _blocks(frames: list) -> Iterator[np.ndarray]:
    for frame in frames:
        samples = frame.to_ndarray().reshape(-1, 2)
        for start in range(0, len(samples), 2048):
            yield np.ascontiguousarray(samples[start : start + 2048], dtype=np.float32)
