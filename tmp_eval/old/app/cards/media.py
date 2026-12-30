"""Pasta com os áudios, as imagens e os demais arquivos dos cartões."""

import hashlib
import html
import re
import unicodedata
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote, unquote

from ..config import DATA_DIR

FOLDER = DATA_DIR / "media"
BLOCK = 1 << 20
RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}
SOUND = re.compile(r"\[sound:([^\]]+)\]")
SOURCE = re.compile(
    r"""(?i)(<(?:img|audio|video|source|object|embed|script|link|image)\b[^>]*?\s(?:src|data|href|xlink:href)\s*=\s*)"""
    r"""(?:"([^"]*)"|'([^']*)'|([^\s>"']+))"""
)
CSS_FILE = re.compile(r"""(?i)(?:url\(|@import)\s*["']?([^"')\s]+)["']?""")


def safe_name(name: str) -> str:
    """Nome aceito pelo Windows, sem pastas. Vazio se não sobrar nada."""
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*\[\]^]', "", name).strip().rstrip(". ")
    stem, dot, suffix = name.partition(".")
    if stem.lower() in RESERVED:
        name = f"{stem}_{dot}{suffix}"
    if len(name.encode()) > 120:
        end = Path(name).suffix[:12]
        name = name.encode()[: 120 - len(end.encode())].decode(errors="ignore") + end
    return name


def path_of(name: str) -> Path | None:
    """Arquivo da pasta de mídia, ou None se não existir ou o nome apontar para fora dela."""
    name = unicodedata.normalize("NFC", name)
    if not name or name != Path(name).name or re.search(r'[/\\:]', name):
        return None
    path = FOLDER / name
    return path if path.is_file() else None


def store(source: BinaryIO, name: str, check: Callable[[], None]) -> tuple[str, bool]:
    """Grava um arquivo e devolve o nome final e se ele é novo.

    Igual ao que já existe: reaproveita. Mesmo nome com outro conteúdo: ganha um sufixo, como no Anki.
    """
    FOLDER.mkdir(parents=True, exist_ok=True)
    partial = FOLDER / f"{hashlib.sha1(name.encode()).hexdigest()[:12]}.parcial"
    digest = hashlib.sha1()
    try:
        with open(partial, "wb") as target:
            while block := source.read(BLOCK):
                check()
                digest.update(block)
                target.write(block)
        path = FOLDER / name
        if path.exists():
            if _digest(path) == digest.hexdigest():
                return name, False
            name = f"{path.stem}-{digest.hexdigest()[:8]}{path.suffix}"
            path = FOLDER / name
            if path.exists():
                return name, False
        partial.replace(path)
        return name, True
    finally:
        partial.unlink(missing_ok=True)


def _digest(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha1").hexdigest()


def _is_local(name: str) -> bool:
    return bool(name) and not re.match(r"(?i)[a-z][a-z0-9+.-]+:|//|#", name)


def references(text: str, css: bool = False) -> set[str]:
    """Nomes dos arquivos citados em um campo, modelo ou CSS."""
    found = {html.unescape(name) for name in SOUND.findall(text)}
    for match in SOURCE.finditer(text):
        name = html.unescape(match[2] or match[3] or match[4] or "")
        if _is_local(name):
            found |= {name, unquote(name)}
    if css or "url(" in text or "@import" in text:
        found |= {unquote(name) for name in CSS_FILE.findall(text) if _is_local(name)}
    return {unicodedata.normalize("NFC", name) for name in found}


def rename(text: str, names: dict[str, str]) -> str:
    """Troca os nomes dos arquivos que mudaram ao importar."""

    def sound(match: re.Match) -> str:
        new = names.get(unicodedata.normalize("NFC", html.unescape(match[1])))
        return f"[sound:{html.escape(new, quote=False)}]" if new else match[0]

    def source(match: re.Match) -> str:
        name = unicodedata.normalize("NFC", html.unescape(match[2] or match[3] or match[4] or ""))
        new = names.get(name) or names.get(unquote(name))
        if not new:
            return match[0]
        return f'{match[1]}"{html.escape(quote(new) if "%" in name else new)}"'

    def sheet(match: re.Match) -> str:
        new = names.get(unicodedata.normalize("NFC", unquote(match[1])))
        return match[0].replace(match[1], quote(new)) if new else match[0]

    if not names:
        return text
    return CSS_FILE.sub(sheet, SOURCE.sub(source, SOUND.sub(sound, text)))


def used_names(notetypes: Iterable[dict], fields: Iterable[str]) -> set[str]:
    """Arquivos citados pelos tipos de nota e pelos campos."""
    names: set[str] = set()
    for notetype in notetypes:
        names |= references(notetype["css"], css=True)
        for template in notetype["tmpls"]:
            names |= references(template["qfmt"]) | references(template["afmt"])
    for field in fields:
        if "[sound:" in field or "<" in field:
            names |= references(field)
    return names


def remove_unused(used: set[str]) -> int:
    """Apaga o que nenhum cartão cita. Como no Anki, nomes com _ no início são sempre mantidos."""
    if not FOLDER.is_dir():
        return 0
    kept = {name.casefold() for name in used}
    removed = 0
    for path in FOLDER.iterdir():
        name = unicodedata.normalize("NFC", path.name)
        if path.is_file() and not name.startswith("_") and name.casefold() not in kept:
            path.unlink(missing_ok=True)
            removed += 1
    return removed
