"""Texto dos cartões: simples, com **negrito** e ~~riscado~~, convertido em HTML para o Anki."""

import html
import re


def to_html(text: str) -> str:
    result = html.escape(text.strip(), quote=False)
    result = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", result, flags=re.DOTALL)
    result = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", result, flags=re.DOTALL)
    return result.replace("\n", "<br>")


def from_html(field: str) -> str | None:
    """Volta para a marcação simples, ou None se houver HTML que ela não representa."""
    if "[sound:" in field or "{{" in field:
        return None
    text = re.sub(r"</?b>", "**", re.sub(r"</?s>", "~~", field))
    text = html.unescape(text.replace("<br>", "\n"))
    return text if to_html(text) == field else None


def plain(text: str) -> str:
    """Uma linha, sem marcação, para listas e buscas."""
    return " ".join(re.sub(r"\*\*|~~", "", text).split())


def corrections(feedback: str) -> list[tuple[str, str]]:
    """Pares (fala original, correção com explicação) extraídos de uma avaliação."""
    feedback = re.sub(r"^(#.*)$", r"\n\1\n", feedback, flags=re.MULTILINE)  # título é sempre um bloco
    blocks = [block.strip() for block in re.split(r"\n\s*\n", feedback)]
    pairs = []
    for i, block in enumerate(blocks):
        if not re.search(r"~~.+?~~", block) or not re.search(r"\*\*.+?\*\*", block):
            continue
        block = re.sub(r"^[-*]\s+", "", block)
        original = re.sub(r"\s*\*\*.+?\*\*", "", block).replace("~~", "")
        corrected = re.sub(r"~~.+?~~\s*", "", block)
        following = blocks[i + 1] if i + 1 < len(blocks) else ""
        explanation = "" if following.startswith("#") or "~~" in following else following
        pairs.append((" ".join(original.split()), "\n\n".join(filter(None, (corrected, explanation)))))
    return pairs
