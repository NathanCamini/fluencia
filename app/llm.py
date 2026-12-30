import json
import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from . import prompts, providers
from .config import Config


class SessionContext(BaseModel):
    topic: str
    language_code: str
    language_name: str


class Suggestions(BaseModel):
    question: str
    first: str
    second: str


class Translation(BaseModel):
    translation: str


class Correction(BaseModel):
    corrected: str
    explanation: str
    translation: str


class Explanation(BaseModel):
    translation: str
    notes: str


class Expression(BaseModel):
    words: list[str]
    kind: Literal[
        "phrasal_verb", "idiom", "separable_verb", "collocation", "fixed_expression", "grammar"
    ]
    meaning: str


class Example(BaseModel):
    text: str
    translation: str


class Word(BaseModel):
    word: str
    lemma: str
    meaning: str


class Analysis(BaseModel):
    expressions: list[Expression]
    tips: list[str]
    examples: list[Example]
    vocabulary: list[Word]


def describe_error(exc: Exception) -> str:
    if isinstance(exc, providers.AIError):
        return str(exc)
    return f"Falha na IA ({type(exc).__name__})."


def finished(text: str) -> list[str]:
    """Valores já completos de um JSON que ainda está sendo escrito."""
    values = re.findall(r'"\w+"\s*:\s*("(?:[^"\\]|\\.)*")', text)
    return [value for v in values if (value := json.loads(v).strip())]


def recent(transcript: str, limit: int = 12_000, step: int = 3_000) -> str:
    """Final da transcrição. O corte avança em blocos para o modelo local reaproveitar o cache."""
    excess = len(transcript) - limit
    return transcript if excess <= 0 else transcript[-(-excess // step) * step :]


class LLM:
    """Ponto único de acesso à IA para a conversa e para a leitura."""

    def __init__(self, cfg: Config):
        self._native = cfg.native_name
        self.realtime = providers.create(cfg.realtime_provider, cfg.realtime_model, cfg)
        self.reviewer = providers.create(cfg.review_provider, cfg.review_model, cfg)
        self.translator = providers.create(cfg.book_provider, cfg.book_model, cfg)
        # Um modelo local só para o livro é grande e lento: enquanto a pessoa lê, a tradução sai do rápido.
        self.heavy_translator = isinstance(self.translator, providers.Ollama) and not any(
            isinstance(p, providers.Ollama) and p.model == self.translator.model
            for p in (self.realtime, self.reviewer)
        )
        if self.heavy_translator:
            self.translator = providers.Ollama(cfg.ollama_url, cfg.book_model, providers.BOOK_TIMEOUT)

    def prepare(self, on_status: Callable[[str], None]) -> None:
        for provider in self.local_models():
            provider.prepare(on_status)

    def local_models(self) -> list[providers.Ollama]:
        """Modelos do Ollama necessários para abrir o app; o do livro, se for outro, é baixado à parte."""
        used = (self.realtime, self.reviewer)
        return list({p.model: p for p in used if isinstance(p, providers.Ollama)}.values())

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

    def suggest(
        self,
        topic: str,
        language: str,
        transcript: str,
        on_items: Callable[[list[str]], None] = lambda _items: None,
    ) -> list[str]:
        """Uma pergunta que puxa o assunto e duas falas prontas. on_items recebe as que já saíram."""
        system = prompts.REALTIME_SYSTEM.format(language=language)
        last = transcript.rpartition("\n")[2].strip()
        # O Whisper fecha a frase com ponto; sem ele, ou com reticências, a fala parou no meio.
        if last and (last.endswith(("...", "…")) or not last.endswith((".", "!", "?", "。", "！", "？"))):
            reminder = prompts.REALTIME_UNFINISHED.format(last=last.rstrip(".… ")[-80:])
        else:
            reminder = prompts.REALTIME_REMINDER
        user = prompts.REALTIME_USER.format(topic=topic, transcript=recent(transcript), reminder=reminder)
        shown = 0

        def on_text(text: str) -> None:
            nonlocal shown
            items = finished(text)
            if len(items) > shown:
                shown = len(items)
                on_items(items)

        # As sugestões aparecem uma a uma na IA local, que é a mais lenta; as outras respondem de uma vez.
        options = {"on_text": on_text} if isinstance(self.realtime, providers.Ollama) else {}
        result = self.realtime.json(system, user, Suggestions, temperature=0.7, **options)
        items = (result.question, result.first, result.second)
        return [item.strip() for item in items if item.strip()]

    def review_prompt(self, topic: str, language: str, transcript: str) -> tuple[str, str]:
        return (
            prompts.REVIEW_SYSTEM.format(language=language, native=self._native),
            prompts.REVIEW_USER.format(topic=topic, transcript=transcript),
        )

    def review(
        self, topic: str, language: str, transcript: str, on_delta: Callable[[str], None]
    ) -> str:
        return self.reviewer.text(*self.review_prompt(topic, language, transcript), on_delta)

    def translate(self, text: str, language: str, before: str, after: str, draft: bool = False) -> str:
        """draft usa o modelo rápido, para quem está esperando na tela."""
        system = prompts.TRANSLATE_SYSTEM.format(language=language, native=self._native)
        user = prompts.TRANSLATE_USER.format(text=text, before=before[-600:], after=after[:300])
        limit = 200 + len(text)  # folga para idiomas que gastam mais tokens por letra
        provider = self.realtime if draft else self.translator
        result = provider.json(system, user, Translation, temperature=0.2, max_tokens=limit)
        translation = " ".join(result.translation.split())
        if not translation:
            raise providers.AIError("A IA devolveu uma tradução vazia.")
        return translation

    def analyze(self, text: str, language: str, translation: str) -> Analysis:
        system = prompts.ANALYSIS_SYSTEM.format(language=language, native=self._native)
        user = prompts.ANALYSIS_USER.format(text=text[:4000], translation=translation[:4000])
        return self.realtime.json(system, user, Analysis, temperature=0.2, max_tokens=1500)

    # ---------- cartões ----------

    @property
    def _teacher(self):
        """A IA da avaliação, que costuma ser a melhor; o Claude Code só devolve texto corrido."""
        return self.realtime if isinstance(self.reviewer, providers.ClaudeCode) else self.reviewer

    def correct(self, text: str, language: str) -> Correction:
        """Versão corrigida e natural de um trecho falado, com explicação e tradução."""
        system = prompts.CORRECT_SYSTEM.format(language=language, native=self._native)
        user = prompts.CORRECT_USER.format(text=text, language=language, native=self._native)
        return self._teacher.json(system, user, Correction, temperature=0.2, max_tokens=500 + 2 * len(text))

    def explain(self, text: str, language: str) -> Explanation:
        """Verso de um cartão: tradução e o que vale lembrar."""
        system = prompts.EXPLAIN_SYSTEM.format(language=language, native=self._native)
        user = prompts.EXPLAIN_USER.format(text=text, native=self._native)
        return self._teacher.json(system, user, Explanation, temperature=0.2, max_tokens=400 + len(text))
