"""Tipos de nota no formato do Anki: os do Fluencia e os que chegam pela importação.

Uma nota criada no app guarda só frente e verso em marcação simples. A importada guarda todos os campos
em HTML e o tipo de nota completo, para aparecer e ser exportada como no Anki.
"""

import html
import json
import re
from collections.abc import Mapping

from .markup import from_html, to_html

IMPORTED = "anki"  # `kind` das notas com campos e tipo próprios
FIELDS = ("Frente", "Verso")
CSS = """.card { font-family: arial; font-size: 20px; line-height: 1.5; text-align: center; }
s { opacity: 0.6; }"""
CLOZE_CSS = f"{CSS}\n.cloze {{ font-weight: bold; color: #4cc2ff; }}"
ANSWER = "{{FrontSide}}\n\n<hr id=answer>\n\n"


def build(
    notetype_id: int,
    name: str,
    fields: tuple[str, ...] | list[str],
    templates: list[tuple[str, str, str]],
    css: str,
    cloze: bool = False,
    modified: int = 1767000000,
    **extra,
) -> dict:
    """Tipo de nota completo. Cada modelo de cartão é (nome, frente, verso)."""
    return {
        "id": notetype_id, "name": name, "type": int(cloze), "mod": modified, "usn": -1, "sortf": 0, "did": None,
        "tmpls": [
            {"name": n, "ord": i, "qfmt": q, "afmt": a, "bqfmt": "", "bafmt": "", "did": None}
            for i, (n, q, a) in enumerate(templates)
        ],
        "flds": [
            {"name": n, "ord": i, "sticky": False, "rtl": False, "font": "Arial", "size": 20}
            for i, n in enumerate(fields)
        ],
        "css": css,
        "latexPre": "\\documentclass[12pt]{article}\n\\begin{document}\n", "latexPost": "\\end{document}",
        "req": [[i, "any", [i]] for i in range(len(templates))], "tags": [], "vers": [], **extra,
    }  # fmt: skip


FORWARD = ("Cartão 1", "{{Frente}}", f"{ANSWER}{{{{Verso}}}}")
BACKWARD = ("Cartão 2", "{{Verso}}", f"{ANSWER}{{{{Frente}}}}")
# Os números são fixos para que exportar de novo não crie outro tipo de nota no Anki.
BUILTIN = {
    "basic": build(1767000000001, "Fluencia", FIELDS, [FORWARD], CSS),
    "reversed": build(1767000000002, "Fluencia (e invertido)", FIELDS, [FORWARD, BACKWARD], CSS),
    "cloze": build(
        1767000000003,
        "Fluencia (lacunas)",
        ("Texto", "Extra"),
        [("Lacunas", "{{cloze:Texto}}", "{{cloze:Texto}}<br>\n{{Extra}}")],
        CLOZE_CSS,
        cloze=True,
    ),
}
NATIVE = {BUILTIN[kind]["id"]: kind for kind in ("basic", "reversed")}


def field_names(notetype: dict) -> list[str]:
    return [field["name"] for field in notetype["flds"]]


def is_cloze(notetype: dict) -> bool:
    return notetype.get("type") == 1


def same_shape(a: dict, b: dict) -> bool:
    """As notas de um servem no outro: mesmos campos e mesmos cartões."""
    return (
        field_names(a) == field_names(b)
        and is_cloze(a) == is_cloze(b)
        and [t["name"] for t in a["tmpls"]] == [t["name"] for t in b["tmpls"]]
    )


def native(notetype: dict, fields: list[str]) -> tuple[str, str, str] | None:
    """(tipo, frente, verso) se a nota couber na marcação simples do app sem perder nada."""
    kind = NATIVE.get(notetype["id"])
    if kind is None or len(fields) != 2:
        return None
    front, back = map(from_html, fields)
    if front is None or back is None:
        return None
    return kind, front, back


def content(note: Mapping, notetypes: dict[int, dict]) -> tuple[dict, list[str]]:
    """Tipo e campos em HTML de qualquer nota."""
    if note["kind"] == IMPORTED:
        return notetypes[note["notetype_id"]], json.loads(note["fields"])
    return BUILTIN[note["kind"]], [to_html(note["front"]), to_html(note["back"])]


def summary(fields: list[str]) -> tuple[str, str]:
    """Primeiro campo e os demais em texto corrido, para a lista e a busca."""
    texts = [strip_html(field) for field in fields]
    return texts[0] if texts else "", " · ".join(filter(None, texts[1:]))


def strip_html(field: str) -> str:
    """Texto sem HTML. As imagens viram o nome do arquivo, e as lacunas, o seu texto."""
    if "<" not in field and "&" not in field and "{{" not in field and "[" not in field:
        return " ".join(field.split())
    text = re.sub(r"(?is)<(style|script)\b.*?</\1>|<!--.*?-->", " ", field)
    text = re.sub(r"""(?i)<img\b[^>]*?\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))[^>]*>""", _image_name, text)
    text = re.sub(r"(?i)<br\s*/?>|</?(?:div|p|li|tr|td|h\d)\b[^>]*>", " ", text)
    text = re.sub(r"<[^>]*>", "", text)
    text = re.sub(r"\[sound:([^\]]*)\]", r" \1 ", text)
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"(?s)\{\{c[\d,]+::((?:(?!\{\{c\d).)*?)(?:::(?:(?!\{\{c\d).)*?)?\}\}", r"\1", text)
    return " ".join(html.unescape(text).split())


def _image_name(match: re.Match) -> str:
    return f" {match[1] or match[2] or match[3] or ''} "
