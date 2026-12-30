"""Leitura dos pacotes do Anki, .apkg e .colpkg, em todos os formatos já usados."""

import json
import shutil
import sqlite3
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO

import zstandard

from ..system import free_disk
from .media import safe_name
from .notetypes import build
from .srs import Kind, Options, day_start, study_day

# Do mais novo ao mais antigo: os pacotes modernos trazem também uma coleção vazia no formato antigo.
COLLECTIONS = ("collection.anki21b", "collection.anki21", "collection.anki2")
IMAGE_OCCLUSION = 6


class ImportFailed(Exception):
    """Erro com mensagem pronta para o usuário."""


@dataclass
class Note:
    """Campos e etiquetas None não vieram no arquivo: ao atualizar, vale o que já estava na nota."""

    id: int
    guid: str
    notetype_id: int
    fields: list[str | None]
    tags: str | None = ""
    modified: int = 0


@dataclass
class Card:
    """Agendamento já nas unidades do Fluencia: due é posição, segundos ou dia."""

    id: int
    note_id: int
    side: int
    deck_id: int
    kind: int = 0
    due: int = 0
    interval: int = 0
    ease: float = 0
    step: int = 0
    reps: int = 0
    lapses: int = 0
    suspended: int = 0


@dataclass
class MediaFile:
    """Arquivo de mídia dentro do pacote."""

    name: str
    archive: Path
    member: str
    size: int
    compressed: bool

    @contextmanager
    def open(self, package: zipfile.ZipFile) -> Iterator[BinaryIO]:
        with package.open(self.member) as raw:
            if self.compressed:
                with zstandard.ZstdDecompressor().stream_reader(raw, read_across_frames=True) as reader:
                    yield reader
            else:
                yield raw


@dataclass
class Package:
    """Conteúdo de uma importação, venha de onde vier."""

    notetypes: dict[int, dict] = field(default_factory=dict)
    decks: dict[int, str] = field(default_factory=dict)
    notes: list[Note] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    # (id, cartão, dia, resposta, tipo, intervalo, intervalo anterior, facilidade, milissegundos)
    reviews: list[tuple] = field(default_factory=list)
    media: list[MediaFile] = field(default_factory=list)
    from_anki: bool = False  # veio do Anki aberto: guarda o vínculo com cada nota
    has_progress: bool = True
    unique: bool = False  # notas repetidas dentro do próprio arquivo entram uma vez só

    def add(self, other: "Package") -> None:
        """Junta outro pacote da mesma coleção, sem repetir o que os dois têm."""
        self.notetypes |= other.notetypes
        self.decks |= other.decks
        for name in ("notes", "cards"):
            known = {row.id for row in getattr(self, name)}
            getattr(self, name).extend(row for row in getattr(other, name) if row.id not in known)
        known = {row[0] for row in self.reviews}
        self.reviews.extend(row for row in other.reviews if row[0] not in known)
        names = {file.name for file in self.media}
        self.media.extend(file for file in other.media if file.name not in names)


def read_package(path: Path, folder: Path, check: Callable[[], None]) -> Package:
    """Lê o pacote usando `folder` para o banco temporário. `check` interrompe se a pessoa cancelar."""
    try:
        with zipfile.ZipFile(path) as package:
            members = {info.filename: info for info in package.infolist()}
            collection = next((name for name in COLLECTIONS if name in members), None)
            if collection is None:
                raise ImportFailed("Este arquivo não é um pacote do Anki.")
            modern = collection == COLLECTIONS[0]
            file = folder / f"{path.stem[:20]}-{len(list(folder.iterdir()))}.db"
            _need_space(folder, members[collection].file_size * (6 if modern else 1))
            with package.open(collection) as source, open(file, "wb") as target:
                if modern:
                    zstandard.ZstdDecompressor().copy_stream(source, target)
                else:
                    shutil.copyfileobj(source, target)
            check()
            media = _media(package, members, path, modern)
    except (zipfile.BadZipFile, zstandard.ZstdError, EOFError) as exc:
        raise ImportFailed("O arquivo está incompleto ou corrompido. Baixe ou exporte de novo.") from exc
    db = sqlite3.connect(file)
    try:
        # O Anki ordena alguns índices com uma regra própria, que o SQLite daqui não conhece.
        db.create_collation("unicase", lambda a, b: (a.casefold() > b.casefold()) - (a.casefold() < b.casefold()))
        db.text_factory = lambda data: data.decode("utf-8", "replace")
        result = _read_collection(db, check)
    except (sqlite3.DatabaseError, KeyError, ValueError, OverflowError, TypeError) as exc:
        raise ImportFailed("Não foi possível ler a coleção dentro do arquivo.") from exc
    finally:
        db.close()
        file.unlink(missing_ok=True)
    result.media = media
    return result


def _need_space(folder: Path, size: int) -> None:
    if free_disk(folder) < size + 2**28:
        raise ImportFailed(f"Falta espaço no disco: a importação precisa de {size / 1e9:.1f} GB livres.")


# ---------- mídia ----------


def _media(package: zipfile.ZipFile, members: dict, path: Path, modern: bool) -> list[MediaFile]:
    """O pacote guarda os arquivos como 0, 1, 2…, com um mapa para os nomes reais."""
    if "media" not in members:
        return []
    data = package.read("media")
    names: list[tuple[str, str]] = []
    if modern:
        data = zstandard.ZstdDecompressor().stream_reader(data).read()
        for index, entry in enumerate(_proto(data).get(1, [])):
            values = _proto(entry)
            number = values[255][0] if 255 in values else index
            names.append((str(number), values.get(1, [b""])[0].decode("utf-8", "replace")))
    elif data.strip():
        names = list(json.loads(data).items())
    return [
        MediaFile(name, path, member, members[member].file_size, modern)
        for member, name in names
        if member in members and safe_name(name)
    ]


# ---------- coleção ----------


def _proto(data: bytes) -> dict[int, list]:
    """Campos de uma mensagem protobuf: inteiros ou bytes, por número."""
    result: dict[int, list] = {}
    position = 0

    def number() -> int:
        nonlocal position
        value = shift = 0
        while True:
            byte = data[position]
            position += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                return value

    try:
        while position < len(data):
            tag = number()
            wire = tag & 7
            if wire == 0:
                value = number()
            else:
                size = {1: 8, 5: 4}.get(wire) or number()
                value = data[position : position + size]
                position += size
            result.setdefault(tag >> 3, []).append(value)
    except IndexError as exc:
        raise ValueError("protobuf incompleto") from exc
    return result


def _text(message: dict[int, list], number: int) -> str:
    return message.get(number, [b""])[0].decode("utf-8", "replace")


def _read_collection(db: sqlite3.Connection, check: Callable[[], None]) -> Package:
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    result = Package()
    created, settings, models, decks = db.execute("SELECT crt, conf, models, decks FROM col").fetchone()
    if "notetypes" in tables:
        offset = db.execute("SELECT val FROM config WHERE key='creationOffset'").fetchone()
        offset = json.loads(offset[0]) if offset else None
        result.notetypes = _modern_notetypes(db)
        result.decks = {i: name.replace("\x1f", "::") for i, name in db.execute("SELECT id, name FROM decks")}
    else:
        offset = json.loads(settings or "{}").get("creationOffset")
        result.notetypes = {int(i): {**model, "id": int(i)} for i, model in json.loads(models).items()}
        result.decks = {int(i): deck["name"] for i, deck in json.loads(decks).items()}
    check()
    if offset is None:
        first_day = study_day(created)
    else:
        first_day = datetime.fromtimestamp(created, timezone(-timedelta(minutes=offset))).toordinal()

    for i, guid, model, modified, tags, fields in db.execute("SELECT id, guid, mid, mod, tags, flds FROM notes"):
        if model in result.notetypes:
            values = fields.split("\x1f")
            count = len(result.notetypes[model]["flds"])
            values = (values + [""] * count)[:count]
            result.notes.append(Note(i, str(guid), model, values, " ".join(tags.split()), modified))
    check()
    known = {note.id for note in result.notes}
    columns = "id, nid, did, ord, type, queue, due, ivl, factor, reps, lapses, left, odue, odid"
    for row in db.execute(f"SELECT {columns} FROM cards ORDER BY id"):
        if row[1] in known:
            result.cards.append(_card(row, first_day))
    check()
    cards = {card.id for card in result.cards}
    started: set[int] = set()
    columns = "id, cid, ease, ivl, lastIvl, factor, time, type"
    for i, card, ease, interval, last, factor, taken, kind in db.execute(f"SELECT {columns} FROM revlog ORDER BY id"):
        if card in cards and i > 0:
            # O Fluencia separa a primeira resposta de um cartão novo, que conta no limite do dia.
            first = kind == 0 and card not in started
            started.add(card)
            code = 0 if first else kind + 1
            day = study_day(i / 1000)
            result.reviews.append((i, card, day, ease, code, interval, last, max(factor, 0) / 1000, taken))
    result.has_progress = bool(result.reviews) or any(card.kind for card in result.cards)
    return result


def _modern_notetypes(db: sqlite3.Connection) -> dict[int, dict]:
    fields: dict[int, list[tuple[str, dict]]] = {}
    for notetype, name, config in db.execute("SELECT ntid, name, config FROM fields ORDER BY ntid, ord"):
        fields.setdefault(notetype, []).append((name, _proto(config)))
    templates: dict[int, list[tuple[str, dict]]] = {}
    for notetype, name, config in db.execute("SELECT ntid, name, config FROM templates ORDER BY ntid, ord"):
        templates.setdefault(notetype, []).append((name, _proto(config)))
    result = {}
    for i, name, modified, config in db.execute("SELECT id, name, mtime_secs, config FROM notetypes"):
        config = _proto(config)
        extra = {"originalStockKind": config[9][0]} if 9 in config else {}
        notetype = build(
            i,
            name,
            [name for name, _ in fields.get(i, [])],
            [(name, _text(c, 1), _text(c, 2)) for name, c in templates.get(i, [])],
            _text(config, 3),
            cloze=config.get(1, [0])[0] == 1,
            modified=modified,
            **extra,
        )
        notetype["sortf"] = config.get(2, [0])[0]
        notetype["latexPre"], notetype["latexPost"] = _text(config, 5), _text(config, 6)
        for field_, (_, c) in zip(notetype["flds"], fields.get(i, [])):
            field_["rtl"] = bool(c.get(2, [0])[0])
            field_["font"], field_["size"] = _text(c, 3) or "Arial", c.get(4, [20])[0]
        result[i] = notetype
    return result


def _card(row: tuple, first_day: int) -> Card:
    i, note, deck, side, kind, queue, due, interval, factor, reps, lapses, left, original_due, original_deck = row
    if original_deck:  # em um baralho filtrado: volta para o de origem
        deck, due = original_deck, original_due or due
    kind = kind if kind in (0, 1, 2, 3) else 0
    step = 0
    if kind == Kind.REVIEW:
        due += first_day
    elif kind != Kind.NEW:
        if due < 10**9:  # etapa de um dia ou mais: o Anki guarda o dia
            due = int(day_start(due + first_day))
        steps = Options().relearning_steps if kind == Kind.RELEARNING else Options().learning_steps
        step = max(0, len(steps) - left % 1000)
    ease = factor / 1000 if factor >= 1300 else 0
    if kind in (Kind.REVIEW, Kind.RELEARNING):
        ease, interval = ease or Options().starting_ease, max(1, interval)
    return Card(i, note, side, deck, kind, max(0, due), max(0, interval), ease, step, reps, lapses, int(queue == -1))
