import logging
import os
import threading
from collections import deque
from collections.abc import Callable

import numpy as np
from faster_whisper import WhisperModel

from .config import SAMPLE_RATE, Config, load_config

log = logging.getLogger(__name__)


def _threads() -> int:
    cores = os.cpu_count() or 4
    return max(2, cores - 1 if cores <= 6 else cores // 2)


class Transcriber:
    def __init__(self, name: str, device: str, on_download: Callable[[], None] = lambda: None):
        self._on_download = on_download
        if device == "cuda":
            try:
                self._model = self._load(name, "cuda", "auto")
                return
            except Exception:
                log.exception("CUDA indisponível; usando CPU")
        self._model = self._load(name, "cpu", "int8")

    def _load(self, name: str, device: str, compute: str) -> WhisperModel:
        options = {"device": device, "compute_type": compute, "cpu_threads": _threads()}
        try:  # abre sem internet quando o modelo já foi baixado
            model = WhisperModel(name, local_files_only=True, **options)
        except Exception:
            self._on_download()
            model = WhisperModel(name, **options)
        segments, _ = model.transcribe(np.zeros(SAMPLE_RATE, np.float32), language="en")
        list(segments)  # aquece o modelo e valida o dispositivo
        return model

    def supports(self, language: str) -> bool:
        return language in self._model.supported_languages

    def transcribe(self, audio: np.ndarray, language: str, draft: bool = False) -> str:
        segments, _ = self._model.transcribe(
            audio,
            language=language,
            beam_size=1,
            condition_on_previous_text=False,
            without_timestamps=True,
            **({"temperature": 0.0} if draft else {}),  # rascunho não repete tentativas
        )
        kept = [s.text.strip() for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8)]
        return " ".join(t for t in kept if t)


class SttWorker:
    """Uma thread: frases completas em ordem e, quando não há nenhuma, a prévia mais recente."""

    def __init__(
        self, cfg: Config, on_ready: Callable[[str], None], on_download: Callable[[], None]
    ):
        self._on_download = on_download
        self._cfg = cfg
        self._on_ready = on_ready
        self._jobs: deque = deque()
        self._preview: tuple | None = None
        self._wake = threading.Condition()
        self._engine: Transcriber | None = None
        self._live: Transcriber | None = None
        threading.Thread(target=self._run, daemon=True).start()

    def supports(self, language: str) -> bool:
        return self._engine is not None and self._engine.supports(language)

    def submit(self, audio: np.ndarray, language: str, on_text: Callable[[str, str], None]) -> None:
        """on_text(texto, erro)"""
        with self._wake:
            self._jobs.append((audio, language, on_text))
            self._preview = None  # a prévia pendente era desta frase
            self._wake.notify()

    def preview(self, audio: np.ndarray, language: str, on_text: Callable[[str], None]) -> None:
        """Rascunho da frase em andamento; substitui o que ainda não foi processado."""
        if self._live is None:
            return
        with self._wake:
            self._preview = (audio, language, on_text)
            self._wake.notify()

    def drain(self, on_drained: Callable[[], None]) -> None:
        """Chama on_drained depois de todas as frases já enfileiradas."""
        with self._wake:
            self._jobs.append((None, "", on_drained))
            self._preview = None
            self._wake.notify()

    def _next(self) -> tuple[bool, tuple]:
        with self._wake:
            self._wake.wait_for(lambda: self._jobs or self._preview)
            if self._jobs:
                return False, self._jobs.popleft()
            job, self._preview = self._preview, None
            return True, job

    def _run(self) -> None:
        cfg = self._cfg
        try:
            self._engine = Transcriber(cfg.whisper_model, cfg.whisper_device, self._on_download)
            if cfg.live_model:
                same = cfg.live_model == cfg.whisper_model
                self._live = (
                    self._engine
                    if same
                    else Transcriber(cfg.live_model, cfg.whisper_device, self._on_download)
                )
        except Exception as exc:
            log.exception("Falha ao carregar o Whisper")
            self._on_ready(str(exc) or type(exc).__name__)
            return
        self._on_ready("")
        while True:
            is_preview, (audio, language, callback) = self._next()
            if audio is None:
                callback()
                continue
            engine = self._live if is_preview else self._engine
            try:
                text, error = engine.transcribe(audio, language, draft=is_preview), ""
            except Exception as exc:
                log.exception("Falha na transcrição")
                text, error = "", str(exc) or type(exc).__name__
            if not is_preview:
                callback(text, error)
            elif text:
                callback(text)


if __name__ == "__main__":  # python -m app.stt -> baixa e valida os modelos
    config = load_config()
    for size in {config.whisper_model, config.live_model} - {""}:
        Transcriber(size, config.whisper_device)
        print(f"Modelo de voz pronto: {size}")
