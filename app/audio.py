import logging
import queue
import threading
from collections import deque
from collections.abc import Callable

import numpy as np
import sounddevice as sd
from pysilero_vad import SileroVoiceActivityDetector

from .config import SAMPLE_RATE

log = logging.getLogger(__name__)

FRAME = SileroVoiceActivityDetector.chunk_samples()  # 512 amostras = 32 ms
FRAME_MS = FRAME * 1000 // SAMPLE_RATE


class Segmenter:
    """Agrupa quadros de áudio em frases, separadas por pausas."""

    START, STAY = 0.5, 0.35  # histerese da probabilidade de voz
    PRE_ROLL_MS = 320
    MIN_SPEECH_MS = 250
    SOFT_LIMIT_MS = 12_000  # a partir daqui, uma pausa curta já basta
    SOFT_PAUSE_MS = 200
    HARD_LIMIT_MS = 25_000

    def __init__(self, pause_ms: int):
        self.pause_ms = pause_ms
        self._pre: deque[bytes] = deque(maxlen=self.PRE_ROLL_MS // FRAME_MS)
        self._reset()

    def _reset(self) -> None:
        self._frames: list[bytes] = []
        self._voiced = 0
        self._silence = 0
        self.speaking = False

    def push(self, frame: bytes, prob: float) -> np.ndarray | None:
        if not self.speaking:
            self._pre.append(frame)
            if prob >= self.START:
                self.speaking = True
                self._frames = list(self._pre)
                self._pre.clear()
                self._voiced = 1
            return None

        self._frames.append(frame)
        if prob >= self.STAY:
            self._voiced += 1
            self._silence = 0
        else:
            self._silence += 1

        length = len(self._frames) * FRAME_MS
        silence = self._silence * FRAME_MS
        pause = self.pause_ms
        if length >= self.SOFT_LIMIT_MS:
            pause = min(pause, self.SOFT_PAUSE_MS)
        if silence >= pause or length >= self.HARD_LIMIT_MS:
            return self.flush()
        return None

    def snapshot(self) -> np.ndarray | None:
        """Áudio da frase em andamento, sem encerrá-la."""
        if self._voiced * FRAME_MS < self.MIN_SPEECH_MS:
            return None
        return np.frombuffer(b"".join(self._frames), np.int16).astype(np.float32) / 32768.0

    def flush(self) -> np.ndarray | None:
        audio = self.snapshot()
        self._reset()
        return audio


class AudioCapture:
    """Microfone -> VAD -> frases. Os callbacks rodam na thread de VAD."""

    STALL_SECONDS = 3
    PREVIEW_FRAMES = 400 // FRAME_MS  # intervalo mínimo entre prévias

    def __init__(self, pause_ms: int, device: int | str | None):
        self._pause_ms = pause_ms
        self._device = device
        self._vad = SileroVoiceActivityDetector()
        self._stream: sd.RawInputStream | None = None
        self._thread: threading.Thread | None = None

    def start(
        self,
        on_utterance: Callable[[np.ndarray], None],
        on_preview: Callable[[np.ndarray], None],
        on_speaking: Callable[[bool], None],
        on_error: Callable[[str], None],
    ) -> None:
        frames: queue.Queue[bytes | None] = queue.Queue()

        def callback(data, _count, _time, status):
            if status:
                log.warning("Áudio: %s", status)
            frames.put(bytes(data))

        stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=FRAME,
            channels=1,
            dtype="int16",
            device=self._device,
            callback=callback,
        )
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self._stream, self._frames = stream, frames
        self._thread = threading.Thread(
            target=self._run, args=(frames, on_utterance, on_preview, on_speaking, on_error), daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Fecha o microfone e entrega a frase em andamento antes de retornar."""
        if self._stream is None:
            return
        stream, self._stream = self._stream, None
        try:
            stream.stop()
            stream.close()
        except sd.PortAudioError:
            log.exception("Falha ao fechar o microfone")
        self._frames.put(None)
        self._thread.join(timeout=5)

    def _run(self, frames, on_utterance, on_preview, on_speaking, on_error) -> None:
        self._vad.reset()
        segmenter = Segmenter(self._pause_ms)
        speaking = False
        stalled = False
        since_preview = 0
        while True:
            try:
                frame = frames.get(timeout=self.STALL_SECONDS)
            except queue.Empty:
                if not stalled:
                    stalled = True
                    on_error("O microfone parou de responder.")
                continue
            if frame is None:
                break
            audio = segmenter.push(frame, self._vad(frame))
            if segmenter.speaking != speaking:
                speaking = segmenter.speaking
                on_speaking(speaking)
            since_preview += 1
            if audio is not None:
                on_utterance(audio)
            elif speaking and since_preview >= self.PREVIEW_FRAMES:
                since_preview = 0
                if (partial := segmenter.snapshot()) is not None:
                    on_preview(partial)
        audio = segmenter.flush()
        if audio is not None:
            on_utterance(audio)
