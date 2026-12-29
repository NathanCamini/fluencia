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
        print(f"Sugestões: {cfg.realtime_provider} / {cfg.realtime_model}")
        if isinstance(llm.realtime, Ollama):
            pull(llm.realtime)
        llm.warm_up()
        ctx = llm.extract_context("Vou falar sobre minhas férias na praia em inglês")
        print(f"  Tema: {ctx.topic} | Idioma: {ctx.language_name} ({ctx.language_code})")
        speech = "Last summer I traveled to the beach with my family."
        for turn in range(2):
            started = time.perf_counter()
            items = llm.suggest(ctx.topic, "inglês", speech)
            seconds = time.perf_counter() - started
            speech += "\nWe stayed there for one week and the weather was great."
        for item in items:
            print(f"  - {item}")
        print(f"  Tempo por sugestão: {seconds:.1f} s")
        if isinstance(llm.realtime, Ollama) and (share := llm.realtime.gpu_share()) is not None:
            print(f"  Modelo na placa de vídeo: {share:.0%}")
        print("[OK] Sugestões")
    except Exception as exc:
        print(f"\n[ERRO] {describe_error(exc)}")
        return 1

    try:
        print(f"Avaliação: {cfg.review_provider} / {cfg.review_model}")
        if isinstance(llm.reviewer, Ollama):
            pull(llm.reviewer)
        elif isinstance(llm.reviewer, ClaudeCode):
            llm.reviewer.check_login()
        print("[OK] Avaliação")
    except Exception as exc:
        # As sessões funcionam sem isto; o app mostra o mesmo aviso ao avaliar.
        print(f"[AVISO] {describe_error(exc)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
