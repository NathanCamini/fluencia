import re
from dataclasses import dataclass

from PySide6.QtCore import QTextBoundaryFinder

# Abreviações que não encerram frase, em minúsculas e sem o ponto final
ABBREVIATIONS = set(
    # inglês
    "mr mrs ms dr st jr sr prof vs e.g i.e mt vol ch fig capt col gen lt sgt rev gov "
    # alemão
    "z.b u.a usw bzw ca evtl ggf hr fr nr vgl d.h sog "
    # francês, espanhol e italiano
    "mme mlle sra dra sig pág "
    # russo
    "т.е т.д т.п г гг им ул стр см т.к др проф".split()
)
WITHOUT_SPACES = {"ja", "zh"}


@dataclass(frozen=True)
class Token:
    start: int
    end: int
    text: str


def _pieces(text: str, kind: QTextBoundaryFinder.BoundaryType) -> list[tuple[int, int]]:
    # Posições em UTF-16; a importação remove os caracteres que ocupariam duas unidades.
    finder = QTextBoundaryFinder(kind, text)
    pieces, start = [], 0
    while (end := finder.toNextBoundary()) != -1:
        pieces.append((start, end))
        start = end
    return pieces


def _ends_with_abbreviation(sentence: str) -> bool:
    match = re.search(r"((?:[^\W\d_]|\.)+)\.$", sentence)
    if not match:
        return False
    word = match[1]
    initials = all(len(part) == 1 and part.isupper() for part in word.split("."))  # "J." e "R.R."
    return word.lower() in ABBREVIATIONS or initials


def word_count(text: str) -> int:
    return len(re.findall(r"[^\W_]+", text))


def joiner(language: str) -> str:
    """O que separa duas frases do mesmo parágrafo."""
    return "" if language in WITHOUT_SPACES else " "


def split_sentences(paragraph: str, language: str) -> list[str]:
    space = joiner(language)
    merged: list[str] = []
    for start, end in _pieces(paragraph, QTextBoundaryFinder.BoundaryType.Sentence):
        sentence = paragraph[start:end].strip()
        if not sentence:
            continue
        # A quebra depois de abreviação, ou antes de minúscula ("— Sim! disse ele"), não é real.
        if merged and (_ends_with_abbreviation(merged[-1]) or sentence[0].islower()):
            merged[-1] += space + sentence
        else:
            merged.append(sentence)
    if language in WITHOUT_SPACES:
        return merged

    # Fragmentos muito curtos ("Yes.") acompanham a frase seguinte.
    sentences: list[str] = []
    carry = ""
    for sentence in merged:
        text = f"{carry} {sentence}" if carry else sentence
        if word_count(text) < 3:
            carry = text
        else:
            sentences.append(text)
            carry = ""
    if carry:
        if sentences:
            sentences[-1] += f" {carry}"
        else:
            sentences.append(carry)
    return sentences


def words(text: str) -> list[Token]:
    """Palavras da frase, com a posição de cada uma."""
    return [
        Token(start, end, text[start:end])
        for start, end in _pieces(text, QTextBoundaryFinder.BoundaryType.Word)
        if any(char.isalnum() for char in text[start:end])
    ]


def locate(expression: list[str], tokens: list[Token]) -> list[int]:
    """Índices das palavras da expressão na frase, na ordem e o mais próximas possível."""
    wanted = [t.text.casefold() for part in expression for t in words(part)]
    texts = [t.text.casefold() for t in tokens]
    best: list[int] = []
    for first, text in enumerate(texts):
        if not wanted or text != wanted[0]:
            continue
        found = [first]
        for word in wanted[1:]:
            following = next((i for i in range(found[-1] + 1, len(texts)) if texts[i] == word), None)
            if following is None:
                break
            found.append(following)
        if len(found) == len(wanted) and (not best or found[-1] - found[0] < best[-1] - best[0]):
            best = found
    return best
