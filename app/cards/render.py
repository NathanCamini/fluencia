"""Monta os cartões como o Anki: modelos com campos, condições, filtros e lacunas (cloze)."""

import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .notetypes import field_names, is_cloze

TOKEN = re.compile(r"(?s)<!--.*?-->|\{\{(.*?)\}\}")
SOUND = re.compile(r"\[sound:([^\]]+)\]")
EMPTY = re.compile(r"(?i)^(?:\s|</?(?:br|div) ?/?>)*$")
CLOZE_OPEN = re.compile(r"\{\{c([\d,]+)::")
RUBY = re.compile(r" ?([^ >]+?)\[(.+?)\]")
HINT = (
    '<a class=hint href="#" onclick="this.style.display=\'none\';'
    "document.getElementById('{id}').style.display='block';return false;\" draggable=false>\n{name}</a>\n"
    '<div id="{id}" class=hint style="display: none">{text}</div>'
)


@dataclass
class Faces:
    """Frente e verso em HTML. Cada som vira [[som:lado:número]], na ordem em que aparece."""

    question: str
    answer: str
    css: str
    question_sounds: list[str] = field(default_factory=list)
    answer_sounds: list[str] = field(default_factory=list)


# ---------- modelos ----------


@dataclass
class _Node:
    """Texto, campo ({{Campo}}) ou bloco condicional ({{#Campo}} e {{^Campo}})."""

    kind: str
    value: str = ""
    children: list["_Node"] = field(default_factory=list)


class TemplateError(ValueError):
    pass


def _parse(template: str) -> list[_Node]:
    root = _Node("root")
    stack, position = [root], 0
    for match in TOKEN.finditer(template):
        stack[-1].children.append(_Node("text", template[position : match.start()]))
        position = match.end()
        if match[1] is None:
            stack[-1].children.append(_Node("text", match[0]))
            continue
        # Uma chave a mais, como em "{{{Campo}}", fica fora do nome.
        tag = match[1].strip().lstrip("{").strip()
        if tag[:1] in ("#", "^"):
            node = _Node(tag[0], tag[1:].strip())
            stack[-1].children.append(node)
            stack.append(node)
        elif tag[:1] == "/":
            if len(stack) == 1 or stack[-1].value != tag[1:].strip():
                raise TemplateError(f"{{{{{tag}}}}} fora do lugar")
            stack.pop()
        else:
            stack[-1].children.append(_Node("field", tag))
    if len(stack) > 1:
        raise TemplateError(f"falta fechar {{{{{stack[-1].kind}{stack[-1].value}}}}}")
    stack[-1].children.append(_Node("text", template[position:]))
    return root.children


def _render(nodes: list[_Node], filled: set[str], replace: Callable[[str], str]) -> str:
    parts = []
    for node in nodes:
        if node.kind == "text":
            parts.append(node.value)
        elif node.kind == "field":
            parts.append(replace(node.value))
        elif (node.value in filled) == (node.kind == "#"):
            parts.append(_render(node.children, filled, replace))
    return "".join(parts)


def _filled(fields: dict[str, str]) -> set[str]:
    return {name for name, value in fields.items() if not EMPTY.match(value)}


# ---------- lacunas ----------


@dataclass
class _Cloze:
    numbers: list[int]
    parts: list["str | _Cloze"] = field(default_factory=list)
    hint: str | None = None


def _parse_cloze(text: str) -> list[str | _Cloze]:
    root: list[str | _Cloze] = []
    stack: list[_Cloze] = []
    position = 0

    def add(piece: str) -> None:
        if not piece:
            return
        if not stack:
            root.append(piece)
            return
        node = stack[-1]
        if node.hint is not None:
            node.hint += piece
            return
        before, separator, hint = piece.partition("::")
        if before:
            node.parts.append(before)
        if separator:
            node.hint = hint

    token = re.compile(r"\{\{c([\d,]+)::|\}\}")
    for match in token.finditer(text):
        add(text[position : match.start()])
        position = match.end()
        if match[1] is not None:
            numbers = [int(n) for n in match[1].split(",") if n.isdigit()]
            stack.append(_Cloze(numbers))
        elif stack:
            node = stack.pop()
            (stack[-1].parts if stack else root).append(node)
        else:
            root.append("}}")
    add(text[position:])
    while stack:  # lacuna sem fechamento: volta a ser texto
        node = stack.pop()
        opened = [f"{{{{c{','.join(map(str, node.numbers))}::", *node.parts]
        (stack[-1].parts if stack else root).extend(opened)
    return root


def cloze_numbers(text: str) -> set[int]:
    numbers: set[int] = set()

    def walk(parts) -> None:
        for part in parts:
            if isinstance(part, _Cloze):
                numbers.update(part.numbers)
                walk(part.parts)

    if "{{c" in text:
        walk(_parse_cloze(text))
    return numbers


def _cloze_html(text: str, number: int, question: bool) -> str:
    """O texto com a lacuna do cartão escondida (frente) ou destacada (verso)."""

    def show(parts) -> str:
        return "".join(part if isinstance(part, str) else node(part) for part in parts)

    def node(cloze: _Cloze) -> str:
        ordinal = ",".join(map(str, cloze.numbers))
        if number not in cloze.numbers:
            return f'<span class="cloze-inactive" data-ordinal="{ordinal}">{show(cloze.parts)}</span>'
        if not question:
            return f'<span class="cloze" data-ordinal="{ordinal}">{show(cloze.parts)}</span>'
        hidden = html.escape(show(cloze.parts), quote=True)
        hint = f"[{cloze.hint}]" if cloze.hint else "[...]"
        return f'<span class="cloze" data-cloze="{hidden}" data-ordinal="{ordinal}">{hint}</span>'

    parts = _parse_cloze(text)
    return show(parts) if number in cloze_numbers(text) else ""


def _cloze_only(text: str, number: int, question: bool) -> str:
    found = []

    def walk(parts) -> None:
        for part in parts:
            if isinstance(part, _Cloze):
                if number in part.numbers:
                    plain = "".join(p if isinstance(p, str) else _cloze_text(p) for p in part.parts)
                    found.append((part.hint or "...") if question else plain)
                walk(part.parts)

    walk(_parse_cloze(text))
    return ", ".join(found)


def _cloze_text(cloze: _Cloze) -> str:
    return "".join(p if isinstance(p, str) else _cloze_text(p) for p in cloze.parts)


# ---------- cartões ----------


def card_numbers(notetype: dict, values: list[str], tags: str = "") -> list[int]:
    """Quais cartões a nota gera, com as mesmas regras do Anki."""
    if is_cloze(notetype):
        numbers = {n for value in values for n in cloze_numbers(value)}
        return sorted(min(n, 500) - 1 for n in numbers if n > 0) or [0]
    filled = _filled({**dict(zip(field_names(notetype), values)), "Tags": tags})
    filled |= {"Deck", "Subdeck", "Type", "Card", "CardFlag"}
    found = []
    for i, template in enumerate(notetype["tmpls"]):
        used: list[str] = []
        try:
            _render(_parse(template["qfmt"]), filled, lambda tag: used.append(tag.rsplit(":", 1)[-1].strip()) or "")
        except TemplateError:
            continue
        if any(name in filled for name in used):
            found.append(i)
    return found or [0]


def _ruby(text: str, form: str) -> str:
    def replace(match: re.Match) -> str:
        if match[2].startswith("sound:"):
            return match[0]
        return form.format(match[1], match[2])

    return RUBY.sub(replace, text.replace("&nbsp;", " "))


RUBY_FORMS = {"furigana": "<ruby><rb>{0}</rb><rt>{1}</rt></ruby>", "kana": "{1}", "kanji": "{0}"}


def faces(notetype: dict, values: list[str], number: int, deck: str, tags: str) -> Faces:
    """Frente e verso do cartão de índice `number`."""
    cloze = is_cloze(notetype)
    template = notetype["tmpls"][0 if cloze else min(number, len(notetype["tmpls"]) - 1)]
    fields = {
        **dict(zip(field_names(notetype), values)),
        "Tags": tags,
        "Type": notetype["name"],
        "Deck": deck,
        "Subdeck": deck.rsplit("::", 1)[-1],
        "CardFlag": "flag0",
        "Card": template["name"],
    }
    filled = _filled(fields) | ({f"c{number + 1}"} if cloze else set())
    result = Faces("", "", notetype["css"])
    front = ""

    def side(source: str, question: bool) -> str:
        def replace(tag: str) -> str:
            *filters, name = [part.strip() for part in tag.split(":")]
            if name == "FrontSide" and not question:
                text = front
            elif name in fields:
                text = fields[name]
            else:
                return f"{{{{{html.escape(tag)}}}}}" if name else ""
            for used in reversed(filters):
                text = _filter(used, text, name, number, question)
            return text

        try:
            return _render(_parse(source), filled, replace)
        except TemplateError as exc:
            return f"<p>Erro no modelo do cartão: {html.escape(str(exc))}.</p>"

    question = side(template["qfmt"], True)
    if EMPTY.match(re.sub(r"(?s)<!--.*?-->", "", question)):
        question = "<p>Este cartão está sem frente: confira os campos.</p>"
    result.question = _collect(question, "q", result.question_sounds)
    front = result.question  # os sons da frente continuam sendo da frente
    result.answer = _collect(side(template["afmt"], False), "a", result.answer_sounds)
    return result


def _filter(name: str, text: str, field_name: str, number: int, question: bool) -> str:
    if name == "text":
        return html.unescape(re.sub(r"(?s)<(style|script)\b.*?</\1>|<!--.*?-->|<[^>]*>", "", text))
    if name == "cloze":
        return _cloze_html(text, number + 1, question)
    if name == "cloze-only":
        return _cloze_only(text, number + 1, question)
    if name in RUBY_FORMS:
        return _ruby(text, RUBY_FORMS[name])
    if name == "hint":
        if EMPTY.match(text):
            return ""
        return HINT.format(id=f"hint{abs(hash((field_name, text))) % 10**9}", name=field_name, text=text)
    if name == "type":
        # O app não corrige o que foi digitado: a frente mostra a lacuna, e o verso, a resposta.
        return "<span class=typed>&nbsp;</span>" if question else f"<span class=typed>{text}</span>"
    if name.startswith("tts"):
        return ""
    return text  # filtros de complementos do Anki


def _collect(text: str, side: str, sounds: list[str]) -> str:
    def replace(match: re.Match) -> str:
        sounds.append(html.unescape(match[1]))
        return f"[[som:{side}:{len(sounds) - 1}]]"

    return SOUND.sub(replace, text)
