"""Leitura de .txt, .csv e .tsv com as diretivas do Anki."""

import csv
import html
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .notetypes import BUILTIN, field_names
from .package import Card, ImportFailed, Note, Package
from .render import EMPTY, card_numbers

SEPARATORS = {"\t": "Tabulação", ",": "Vírgula", ";": "Ponto e vírgula", "|": "Barra vertical", ":": "Dois-pontos", " ": "Espaço"}
NAMES = {"tab": "\t", "comma": ",", "semicolon": ";", "pipe": "|", "colon": ":", "space": " "}
# Destino de uma coluna que não é campo do cartão
IGNORE, TAGS, DECK, NOTETYPE, GUID = "", "#tags", "#deck", "#notetype", "#guid"


@dataclass
class TextFile:
    """Arquivo aberto, com o que as diretivas disseram e o que foi deduzido."""

    path: Path
    body: str
    separator: str
    is_html: bool
    columns: dict[int, str] = field(default_factory=dict)  # colunas especiais, a partir de 0
    names: list[str] = field(default_factory=list)  # de #columns
    notetype: str = ""
    deck: str = ""
    tags: str = ""
    policy: str = ""  # de #if matches
    rows: list[list[str]] = field(default_factory=list)

    @property
    def width(self) -> int:
        return max((len(row) for row in self.rows[:1000]), default=0)

    def split(self, separator: str) -> None:
        """Separa as colunas. Aspas protegem o separador e as quebras de linha."""
        self.separator = separator
        csv.field_size_limit(2**31 - 1)
        reader = csv.reader(_lines(self.body), delimiter=separator, quotechar='"', doublequote=True)
        try:
            self.rows = [row for row in reader if any(cell.strip() for cell in row)]
        except csv.Error as exc:
            raise ImportFailed(f"Não foi possível separar as colunas com {SEPARATORS[separator].lower()}.") from exc

    def guess_columns(self, notetype: dict) -> list[str]:
        """Destino sugerido para cada coluna: diretivas, depois nomes iguais, depois a ordem."""
        fields = field_names(notetype)
        result = [self.columns.get(i, IGNORE) for i in range(self.width)]
        by_name = {name.casefold(): name for name in fields}
        for i, name in enumerate(self.names[: self.width]):
            if not result[i]:
                result[i] = by_name.get(name.strip().casefold(), IGNORE)
        if not any(target in fields for target in result):
            free = iter(fields)
            result = [target or next(free, IGNORE) for target in result]
        return result

    def package(self, columns: list[str], notetype: dict, notetypes: dict[int, dict], deck: str) -> Package:
        """Monta as notas. `deck` vale para as linhas sem baralho próprio."""
        result = Package(has_progress=False, unique=True)
        by_name = {t["name"].casefold(): t for t in (*notetypes.values(), *BUILTIN.values())}
        decks: dict[str, int] = {}
        special = {target: i for i, target in enumerate(columns) if target.startswith("#")}

        def cell(row: list[str], target: str) -> str:
            index = special.get(target)
            return row[index].strip() if index is not None and index < len(row) else ""

        ordered = [i for i, target in enumerate(columns) if not target.startswith("#")]
        for number, row in enumerate(self.rows, 1):
            model = by_name.get(cell(row, NOTETYPE).casefold()) if NOTETYPE in special else None
            if model is None:
                model = notetype
                pairs = {columns[i]: i for i in reversed(ordered) if columns[i] != IGNORE}
                values = [
                    (row[pairs[f]] if pairs[f] < len(row) else "") if f in pairs else None for f in field_names(model)
                ]
            else:
                # Cada linha tem seu tipo: os campos vêm na ordem, como na exportação do Anki.
                values = [row[i] if i < len(row) else "" for i in ordered][: len(model["flds"])]
                values += [""] * (len(model["flds"]) - len(values))
            values = [None if value is None else self._field(value) for value in values]
            if all(EMPTY.match(value or "") for value in values):
                continue
            tags = " ".join(dict.fromkeys(f"{self.tags} {cell(row, TAGS)}".split()))
            if not tags and TAGS not in special:
                tags = None
            name = cell(row, DECK) or deck
            deck_id = decks.setdefault(name, len(decks) + 1)
            result.notetypes[model["id"]] = model
            result.notes.append(Note(number, cell(row, GUID), model["id"], values, tags))
            for side in card_numbers(model, [value or "" for value in values], tags or ""):
                result.cards.append(Card(len(result.cards) + 1, number, side, deck_id, due=number))
        result.decks = {i: name for name, i in decks.items()}
        return result

    def _field(self, text: str) -> str:
        text = text.strip()
        if self.is_html:
            return text
        return html.escape(text, quote=False).replace("\r\n", "\n").replace("\n", "<br>")


def _lines(body: str):
    """Linhas sem os comentários do Anki (#), exceto dentro de um campo entre aspas."""
    quoted = False
    for line in body.splitlines(keepends=True):
        if not quoted and line.startswith("#"):
            continue
        if line.count('"') % 2:
            quoted = not quoted
        yield line


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def _guess_separator(body: str) -> str:
    """O separador que divide as primeiras linhas em mais colunas, sempre na mesma quantidade."""
    sample = "".join(list(_lines(body))[:200])
    best, score = "\t", 0.0
    for separator in SEPARATORS:
        if separator in ": ":  # comuns demais no meio de um texto
            continue
        try:
            widths = Counter(len(row) for row in csv.reader(sample.splitlines(keepends=True), delimiter=separator) if row)
        except csv.Error:
            continue
        if not widths:
            continue
        width, count = widths.most_common(1)[0]
        if width > 1 and (value := count / widths.total() + min(width, 10) / 100) > score:
            best, score = separator, value
    return best


def read_text(path: Path) -> TextFile:
    body = _decode(path.read_bytes())
    if "\x00" in body[:4096]:
        raise ImportFailed("Este arquivo não é de texto.")
    directives: dict[str, str] = {}
    for line in body.splitlines():
        match = re.match(r"#\s*([^:]+?)\s*:(.*)$", line)
        if not match:
            break
        directives[match[1].strip().lower()] = match[2] if match[1].strip().lower() == "separator" else match[2].strip()

    declared = directives.get("separator")
    separator = None
    if declared:
        separator = NAMES.get(declared.strip().lower()) or declared[:1]
        separator = separator if separator in SEPARATORS else None
    result = TextFile(path, body, separator or _guess_separator(body), False)
    result.split(result.separator)
    if not result.rows:
        raise ImportFailed("O arquivo não tem linhas para importar.")

    if "html" in directives:
        result.is_html = directives["html"].lower() == "true"
    else:
        result.is_html = any(re.search(r"(?i)</?[a-z][^<>]*>|&[a-z]+;|&#\d+;", cell) for row in result.rows for cell in row)
    for name, target in (("tags", TAGS), ("deck", DECK), ("notetype", NOTETYPE), ("guid", GUID)):
        value = directives.get(f"{name} column", "")
        if value.isdigit() and int(value) > 0:
            result.columns[int(value) - 1] = target
    result.notetype, result.deck = directives.get("notetype", ""), directives.get("deck", "")
    result.tags = directives.get("tags", "")
    result.policy = directives.get("if matches", "").lower()
    if "columns" in directives:
        result.names = next(csv.reader([directives["columns"]], delimiter=result.separator), [])
    return result
