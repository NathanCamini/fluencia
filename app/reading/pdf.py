import re
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterator
from ctypes import byref, c_double
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from .segment import word_count

ENDINGS = tuple(".!?…:;»\"”’)]")
OPENINGS = tuple("\"“«„—–-")
HYPHENS = ("-", "¬", "\u00ad")
CONJUNCTIONS = re.compile(r"(und|oder|and|or|и|или|et|ou|y|o|e)\b")
ROMAN = r"(?=[ivxlc])(?:c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
PAGE_NUMBER = re.compile(rf"[\s\-–—]*(?:\d+|{ROMAN})[\s\-–—]*", re.IGNORECASE)

MARGIN_NUMBER = re.compile(r"(\d*)\W*(.*?)\W*(\d*)")
REPEATED = 3  # páginas com o mesmo texto na margem para que ele seja um cabeçalho ou rodapé

_pdfium = threading.Lock()  # o PDFium não aceita duas threads ao mesmo tempo


class PdfError(Exception):
    """Erro com mensagem pronta para o usuário."""


@dataclass
class Line:
    text: str
    left: float
    right: float
    y: float
    size: float


def _font_size(page, index: int) -> float:
    matrix = raw.FS_MATRIX()
    scale = abs(matrix.d or matrix.b) if raw.FPDFText_GetMatrix(page, index, byref(matrix)) else 1
    return raw.FPDFText_GetFontSize(page, index) * (scale or 1) or 10


def _lines(page) -> list[Line]:
    """Agrupa os caracteres da página em linhas, pela altura da linha de base."""
    lines: list[Line] = []
    text: list[str] = []
    x, y = c_double(), c_double()
    first = last = 0
    base = size = 0.0

    def close() -> None:
        content = " ".join("".join(text).split())
        text.clear()
        if not content or PAGE_NUMBER.fullmatch(content):
            return
        left, right, bottom, top = c_double(), c_double(), c_double(), c_double()
        raw.FPDFText_GetCharBox(page, first, byref(left), byref(right), byref(bottom), byref(top))
        start = left.value
        raw.FPDFText_GetCharBox(page, last, byref(left), byref(right), byref(bottom), byref(top))
        lines.append(Line(content, start, right.value, base, _font_size(page, (first + last) // 2)))

    for i in range(raw.FPDFText_CountChars(page)):
        code = raw.FPDFText_GetUnicode(page, i)
        if code in (0x02, 0xFFFE):  # hífen de fim de linha, segundo o PDFium
            code = 0x2D
        if code < 0x20 or 0xD800 <= code <= 0xDFFF or code > 0xFFFF:
            text.append(" ")
            continue
        char = chr(code)
        if char.isspace():
            text.append(" ")
            continue
        raw.FPDFText_GetCharOrigin(page, i, byref(x), byref(y))
        if not any(part != " " for part in text):
            text.clear()
            first, base, size = i, y.value, _font_size(page, i)
        elif abs(y.value - base) > size * 0.5:
            close()
            first, base, size = i, y.value, _font_size(page, i)
        text.append(char)
        last = i
    close()
    return lines


def _running_key(line: Line, number: int) -> tuple:
    """O que se repete em um cabeçalho: o texto, a altura e o número, que acompanha o da página."""
    before, text, after = MARGIN_NUMBER.fullmatch(line.text).groups()
    printed = before or after
    return text.casefold(), round(line.y / 4), int(printed) - number if printed else None


def _without_running_titles(pages: dict[int, list[Line]]) -> list[list[Line]]:
    """Tira o título, o autor ou o capítulo que se repete no alto e no pé das páginas."""
    margins = {}
    for number, lines in pages.items():
        by_height = sorted(lines, key=lambda line: line.y)
        ends = {id(line): line for line in (*by_height[:2], *by_height[-2:])}
        margins[number] = {key: _running_key(line, number) for key, line in ends.items()}
    count = Counter(key for keys in margins.values() for key in set(keys.values()))
    return [
        [line for line in lines if count[margins[number].get(id(line))] < REPEATED]
        for number, lines in pages.items()
    ]


def _join(previous: str, following: str) -> str:
    """Junta duas linhas e desfaz a hifenização de fim de linha."""
    hyphenated = previous.endswith(HYPHENS) and previous[-2:-1].isalpha()
    if hyphenated and following[:1].islower() and not CONJUNCTIONS.match(following):
        return previous[:-1] + following
    return f"{previous} {following}"


def _starts_new(text: str) -> bool:
    return text[:1].isupper() or text.startswith(OPENINGS)


def _paragraphs(pages: list[list[Line]]) -> list[str]:
    paragraphs: list[str] = []
    open_text = ""  # parágrafo em construção, que pode atravessar páginas

    def flush() -> None:
        nonlocal open_text
        if any(char.isalpha() for char in open_text):
            paragraphs.append(open_text)
        open_text = ""

    for lines in pages:
        if not lines:
            continue
        gaps = [a.y - b.y for a, b in zip(lines, lines[1:]) if a.y > b.y]
        usual_gap = median(gaps) if gaps else 14
        margin = min(line.left for line in lines)
        edge = max(line.right for line in lines)

        first = lines[0]
        if open_text and _starts_new(first.text) and (open_text.endswith(ENDINGS) or word_count(open_text) <= 8):
            flush()
        open_text = _join(open_text, first.text) if open_text else first.text

        for previous, line in zip(lines, lines[1:]):
            gap = previous.y - line.y
            ended = previous.text.endswith(ENDINGS)
            short = previous.right < edge - line.size * 4
            alone = open_text == previous.text  # linha curta no meio de um parágrafo não é título
            title = alone and not ended and short and word_count(previous.text) <= 8 and _starts_new(line.text)
            if (
                gap > usual_gap * 1.45
                or gap < 0
                or abs(previous.size - line.size) > 1.5
                or (ended and (short or line.left - margin > line.size * 1.2))
                or title
            ):
                flush()
                open_text = line.text
            else:
                open_text = _join(open_text, line.text)
    flush()
    return paragraphs


def _open(path: Path) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        locked = "password" in str(exc).lower()
        raise PdfError("Este PDF tem senha." if locked else "Não foi possível abrir este PDF.") from exc


def page_count(path: Path) -> int:
    with _pdfium:
        document = _open(path)
        try:
            return len(document)
        finally:
            document.close()


def thumbnails(path: Path, width: int, height: int) -> Iterator[tuple[int, int, int, int, bytes]]:
    """Cada página reduzida para caber na medida: número, largura, altura, bytes por linha e pixels BGRx."""
    with _pdfium:
        document = _open(path)
        total = len(document)
    try:
        for number in range(total):
            with _pdfium:
                page = document[number]
                scale = min(width / page.get_width(), height / page.get_height())
                bitmap = page.render(scale=scale, prefer_bgrx=True, force_bitmap_format=raw.FPDFBitmap_BGRx)
                image = number, bitmap.width, bitmap.height, bitmap.stride, bytes(bitmap.buffer)
                bitmap.close()
                page.close()
            yield image
    finally:
        with _pdfium:
            document.close()


def extract(
    path: Path, on_page: Callable[[int, int], None], skipped: Collection[int] = ()
) -> tuple[str, list[str]]:
    """Título e parágrafos do PDF, sem as páginas de skipped, contadas a partir de 0."""
    with _pdfium:
        document = _open(path)
        try:
            numbers = [number for number in range(len(document)) if number not in skipped]
            pages = {}
            for done, number in enumerate(numbers, 1):
                on_page(done, len(numbers))
                page = document[number]
                text = page.get_textpage()
                pages[number] = _lines(text.raw)
                text.close()
                page.close()
            title = (document.get_metadata_dict().get("Title") or "").strip()
        finally:
            document.close()
    paragraphs = _paragraphs(_without_running_titles(pages))
    if not paragraphs:
        raise PdfError("Este PDF não tem texto. Se for escaneado, é preciso passar por OCR antes.")
    return title if len(title) > 2 else path.stem, paragraphs
