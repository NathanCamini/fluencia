"""python -m app.check -> baixa os modelos locais e testa a IA configurada."""

import sys
import time

from .config import load_config
from .llm import LLM, describe_error
from .providers import ClaudeCode, Ollama


def pull(model: Ollama) -> None:
    last = ""
    for status, done, total in model.pull():
        line = f"  {model.model}: {status}" + (f" {done * 100 // total}%" if total else "")
        if line != last:
            print(f"\r{line:<78}", end="", flush=True)
            last = line
    print()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    cfg = load_config()
    if problem := cfg.problem():
        print(f"[ERRO] {problem}")
        return 1
    llm = LLM(cfg)

    try:
        for model in [*llm.local_models(), *([llm.translator] if llm.heavy_translator else [])]:
            pull(model)
        print(f"Sugestões e dicas: {cfg.realtime_provider} / {cfg.realtime_model}")
        llm.warm_up()
        ctx = llm.extract_context("Vou falar sobre minhas férias na praia em inglês")
        print(f"  Tema: {ctx.topic} | Idioma: {ctx.language_name} ({ctx.language_code})")
        speech = "Last summer I traveled to the beach with my family."
        for _ in range(2):
            started = time.perf_counter()
            items = llm.suggest(ctx.topic, "inglês", speech)
            seconds = time.perf_counter() - started
            speech += "\nWe stayed there for one week and the weather was great."
        for item in items:
            print(f"  - {item}")
        print(f"  Tempo por sugestão: {seconds:.1f} s")
        if isinstance(llm.realtime, Ollama) and (share := llm.realtime.gpu_share()) is not None:
            print(f"  Modelo na placa de vídeo: {share:.0%}")

        print(f"Tradução do livro: {cfg.book_provider} / {cfg.book_model}")
        sentence = "He had given up hope of ever finding his way back home."
        for before in ("It was dark.", "The road was empty."):
            started = time.perf_counter()
            translation = llm.translate(sentence, "inglês", before, "")
            seconds = time.perf_counter() - started
        print(f"  {translation}\n  Tempo por frase: {seconds:.1f} s")
        started = time.perf_counter()
        analysis = llm.analyze(sentence, "inglês", translation)
        print(f"  Expressões: {', '.join(' '.join(e.words) for e in analysis.expressions) or 'nenhuma'}")
        print(f"  Tempo das dicas: {time.perf_counter() - started:.1f} s")

        print(f"Avaliação da conversa: {cfg.review_provider} / {cfg.review_model}")
        if isinstance(llm.reviewer, ClaudeCode):
            llm.reviewer.check_login()
        print("[OK]")
    except Exception as exc:
        print(f"\n[ERRO] {describe_error(exc)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
