from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, Field

from . import prompts, providers
from .config import Config


class SessionContext(BaseModel):
    topic: str
    language_code: str
    language_name: str


class Suggestions(BaseModel):
    suggestions: Annotated[list[str], Field(description="3 continuações")]


def describe_error(exc: Exception) -> str:
    if isinstance(exc, providers.AIError):
        return str(exc)
    return f"Falha na IA ({type(exc).__name__})."


def recent(transcript: str, limit: int = 12_000, step: int = 3_000) -> str:
    """Final da transcrição. O corte avança em blocos para o modelo local reaproveitar o cache."""
    excess = len(transcript) - limit
    return transcript if excess <= 0 else transcript[-(-excess // step) * step :]


class LLM:
    def __init__(self, cfg: Config):
        self._native = cfg.native_name
        self.realtime = providers.create(cfg.realtime_provider, cfg.realtime_model, cfg)
        self.reviewer = providers.create(cfg.review_provider, cfg.review_model, cfg)

    def prepare(self, on_status: Callable[[str], None]) -> None:
        for provider in (self.realtime, self.reviewer):
            if isinstance(provider, providers.Ollama):
                provider.prepare(on_status)

    def warm_up(self) -> None:
        self.realtime.warm_up()

    def extract_context(self, speech: str) -> SessionContext:
        system = prompts.CONTEXT_SYSTEM.format(native=self._native)
        result = self.realtime.json(system, speech, SessionContext, temperature=0)
        topic = result.topic.strip().rstrip(".")
        return SessionContext(
            topic=topic[:1].upper() + topic[1:],
            language_code=result.language_code.strip().lower().split("-")[0],
            language_name=result.language_name.strip(),
        )

    def suggest(self, topic: str, language: str, transcript: str) -> list[str]:
        system = prompts.REALTIME_SYSTEM.format(language=language)
        user = prompts.REALTIME_USER.format(topic=topic, transcript=recent(transcript))
        result = self.realtime.json(system, user, Suggestions, temperature=0.7)
        return [s.strip() for s in result.suggestions if s.strip()][:3]

    def review_prompt(self, topic: str, language: str, transcript: str) -> tuple[str, str]:
        return (
            prompts.REVIEW_SYSTEM.format(language=language, native=self._native),
            prompts.REVIEW_USER.format(topic=topic, transcript=transcript),
        )

    def review(
        self, topic: str, language: str, transcript: str, on_delta: Callable[[str], None]
    ) -> str:
        return self.reviewer.text(*self.review_prompt(topic, language, transcript), on_delta)
