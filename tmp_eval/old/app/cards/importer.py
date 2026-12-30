"""Grava uma importação no banco: duplicatas, progresso, baralho de destino e mídia."""

import json
import secrets
import sqlite3
import time
import unicodedata
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import zstandard

from ..system import free_disk
from . import media
from .notetypes import BUILTIN, IMPORTED, NATIVE, content, native, same_shape, strip_html, summary
from .package import Card, ImportFailed, Note, Package

UPDATE, SKIP, NEW = "update", "skip", "new"  # o que fazer com uma nota que já existe
Progress = Callable[[str, int, int], None]


class Cancelled(Exception):
    pass


@dataclass
class ImportOptions:
    duplicates: str = UPDATE
    keep_progress: bool = True
    deck: str = ""  # vazio mantém os baralhos do arquivo


@dataclass
class Report:
    read: int = 0
    added: int = 0
    updated: int = 0
    ignored: int = 0
    cards: int = 0
    media_new: int = 0
    media_known: int = 0
    media_failed: int = 0
    decks: list[str] = field(default_factory=list)


class _Known:
    """Notas que já estão no app, por identificador e pelo primeiro campo."""

    def __init__(self, db: sqlite3.Connection):
        self.by_guid: dict[str, int] = {}
        self.by_field: dict[tuple, int] = {}
        for i, guid, kind, notetype, front in db.execute(
            "SELECT id, guid, kind, notetype_id, CASE kind WHEN ? THEN front ELSE NULL END FROM notes", (IMPORTED,)
        ):
            self.by_guid[guid] = i
            if front:
                self.by_field.setdefault((notetype, front), i)
        rows = db.execute("SELECT id, kind, front, back FROM notes WHERE kind<>?", (IMPORTED,)).fetchall()
        for i, kind, front, back in rows:
            _, fields = content({"kind": kind, "front": front, "back": back}, {})
            self.by_field.setdefault((0, strip_html(fields[0])), i)

    @staticmethod
    def key(notetype_id: int, first: str) -> tuple | None:
        """Só compara notas do mesmo tipo. Os dois tipos simples do app contam como um."""
        text = strip_html(first)
        return (0 if notetype_id in NATIVE else notetype_id, text) if text else None

    def find(self, note: Note, notetype_id: int) -> int | None:
        if note.guid and note.guid in self.by_guid:
            return self.by_guid[note.guid]
        key = self.key(notetype_id, note.fields[0] or "")
        return self.by_field.get(key) if key else None


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=30)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def load_notetypes(db: sqlite3.Connection) -> dict[int, dict]:
    """Os tipos do app e os importados."""
    stored = {i: json.loads(data) for i, data in db.execute("SELECT id, data FROM notetypes")}
    return {notetype["id"]: notetype for notetype in BUILTIN.values()} | stored


def count_known(package: Package, path: Path) -> int:
    """Quantas notas do pacote já estão no app."""
    db = connect(path)
    try:
        known, mapping = _Known(db), _map_notetypes(package, load_notetypes(db))[0]
        return sum(known.find(note, mapping[note.notetype_id]) is not None for note in package.notes)
    finally:
        db.close()


def _map_notetypes(package: Package, current: dict[int, dict]) -> tuple[dict[int, int], dict[int, dict]]:
    """Número de cada tipo no app, e os tipos a gravar."""
    mapping: dict[int, int] = {}
    fresh: dict[int, dict] = {}
    used = {note.notetype_id for note in package.notes}
    for i in used:
        notetype = package.notetypes[i]
        everything = {**current, **fresh}
        same = everything.get(i)
        if same is None or not same_shape(same, notetype):
            same = next(
                (t for t in everything.values() if t["name"] == notetype["name"] and same_shape(t, notetype)), None
            )
        if same is not None:
            mapping[i] = same["id"]
            if notetype["mod"] > same["mod"]:
                fresh[same["id"]] = {**notetype, "id": same["id"]}
            continue
        target = i
        while target in everything:
            target = int(time.time() * 1000) + len(everything)
        mapping[i] = target
        fresh[target] = {**notetype, "id": target}
    return mapping, fresh


def run(package: Package, options: ImportOptions, path: Path, progress: Progress, check: Callable[[], None]) -> Report:
    """Importa tudo ou nada: em caso de erro ou cancelamento, o app fica como estava."""
    report = Report(read=len(package.notes))
    created: list[str] = []
    db = connect(path)
    try:
        renamed = _copy_media(package, report, created, progress, check)
        for attempt in range(3):
            check()
            progress("Preparando as notas…", 0, 0)
            batch = _prepare(package, options, db, renamed, report, check)
            progress("Gravando…", 0, 0)
            try:
                batch.save(db)
                break
            except sqlite3.IntegrityError:  # algo foi criado no app enquanto o lote era preparado
                if attempt == 2:
                    raise
    except BaseException:
        for name in created:
            (media.FOLDER / name).unlink(missing_ok=True)
        raise
    finally:
        db.close()
    return report


def _copy_media(
    package: Package, report: Report, created: list[str], progress: Progress, check: Callable[[], None]
) -> dict[str, str]:
    """Copia os arquivos e devolve os que precisaram mudar de nome."""
    size = sum(file.size for file in package.media)
    if free_disk(media.FOLDER) < size * 1.1 + 2**28:
        raise ImportFailed(f"Falta espaço no disco: a mídia ocupa {size / 1e9:.1f} GB.")
    renamed: dict[str, str] = {}
    archives = {path: zipfile.ZipFile(path) for path in {file.archive for file in package.media}}
    report.media_new = report.media_known = report.media_failed = 0
    try:
        for i, file in enumerate(package.media):
            check()
            if i % 20 == 0:
                progress("Copiando áudios e imagens", i, len(package.media))
            try:
                with file.open(archives[file.archive]) as source:
                    name, new = media.store(source, media.safe_name(file.name), check)
            except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error, zstandard.ZstdError):
                report.media_failed += 1
                continue
            if new:
                created.append(name)
                report.media_new += 1
            else:
                report.media_known += 1
            original = unicodedata.normalize("NFC", file.name)
            if name != original:
                renamed[original] = name
    finally:
        for archive in archives.values():
            archive.close()
    return renamed


class _Ids:
    """Números livres: mantém o original quando dá, como o Anki."""

    def __init__(self, db: sqlite3.Connection, table: str):
        self._used = {row[0] for row in db.execute(f"SELECT id FROM {table}")}
        self._next = max(int(time.time() * 1000), max(self._used, default=0) + 1)

    def take(self, wanted: int = 0) -> int:
        if wanted < 10**11 or wanted in self._used:  # os números do Anki são milissegundos
            while self._next in self._used:
                self._next += 1
            wanted = self._next
        self._used.add(wanted)
        return wanted

    def near(self, wanted: int) -> int:
        """Para as revisões, em que o número é o momento da resposta."""
        while wanted in self._used:
            wanted += 1
        self._used.add(wanted)
        return wanted


@dataclass
class _Batch:
    """Linhas prontas para gravar de uma vez."""

    notetypes: list[tuple] = field(default_factory=list)
    decks: list[tuple] = field(default_factory=list)
    notes: list[tuple] = field(default_factory=list)
    changed_notes: list[tuple] = field(default_factory=list)
    cards: list[tuple] = field(default_factory=list)
    changed_cards: list[tuple] = field(default_factory=list)
    reviews: list[tuple] = field(default_factory=list)

    def save(self, db: sqlite3.Connection) -> None:
        db.execute("BEGIN IMMEDIATE")
        try:
            for sql, rows in (
                (
                    "INSERT INTO notetypes (id, name, data) VALUES (?,?,?)"
                    " ON CONFLICT (id) DO UPDATE SET name=excluded.name, data=excluded.data",
                    self.notetypes,
                ),
                ("INSERT INTO decks (id, name, options) VALUES (?,?,'{}')", self.decks),
                (
                    "INSERT INTO notes (kind, notetype_id, fields, front, back, tags, modified_at, anki_id, guid, id)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    self.notes,
                ),
                (
                    "UPDATE notes SET kind=?, notetype_id=?, fields=?, front=?, back=?, tags=?, modified_at=?,"
                    " anki_id=COALESCE(?, anki_id) WHERE id=?",
                    self.changed_notes,
                ),
                (
                    "INSERT INTO cards (kind, due, interval, ease, step, reps, lapses, suspended, id, note_id, side,"
                    " deck_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    self.cards,
                ),
                (
                    "UPDATE cards SET kind=?, due=?, interval=?, ease=?, step=?, reps=?, lapses=?, suspended=?,"
                    " buried_until=0 WHERE id=?",
                    self.changed_cards,
                ),
                (
                    "INSERT INTO reviews (id, card_id, day, rating, kind, interval, last_interval, ease, duration_ms)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    self.reviews,
                ),
            ):
                db.executemany(sql, rows)
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise


def _schedule(card: Card) -> tuple:
    return card.kind, card.due, card.interval, card.ease, card.step, card.reps, card.lapses, card.suspended


def _prepare(
    package: Package,
    options: ImportOptions,
    db: sqlite3.Connection,
    renamed: dict[str, str],
    report: Report,
    check: Callable[[], None],
) -> _Batch:
    batch, current = _Batch(), load_notetypes(db)
    known = _Known(db)
    mapping, fresh = _map_notetypes(package, current)
    if renamed:
        fresh = {i: _rename_in_notetype(notetype, renamed) for i, notetype in fresh.items()}
    notetypes = {**current, **fresh}
    report.added = report.updated = report.ignored = report.cards = 0

    keep = options.keep_progress and package.has_progress
    note_ids, now = _Ids(db, "notes"), int(time.time())
    placed: dict[int, int] = {}  # nota do pacote -> nota do app
    before: set[int] = set()  # notas que já estavam no app
    fresh_notes: set[int] = set()
    used_types: set[int] = set()
    for index, note in enumerate(package.notes):
        if index % 2000 == 0:
            check()
        notetype = notetypes[mapping[note.notetype_id]]
        fields = [value and media.rename(value, renamed) for value in note.fields]
        found = known.find(note, notetype["id"])
        if found is not None and (options.duplicates == SKIP or (package.unique and found in fresh_notes)):
            report.ignored += 1
            continue
        update = found is not None and options.duplicates == UPDATE
        tags = note.tags
        if update and (tags is None or None in fields):
            fields, tags = _complete(db, notetypes, found, fields, tags)
        fields = [value or "" for value in fields]
        simple = native(notetype, fields)
        if simple:
            row = (simple[0], None, "", *simple[1:])
        else:
            used_types.add(notetype["id"])
            row = (IMPORTED, notetype["id"], json.dumps(fields, ensure_ascii=False), *summary(fields))
        row += (tags or "", note.modified or now, note.id if package.from_anki else None)
        if update:
            report.updated += 1
            before.add(found)
            placed[note.id] = found
            batch.changed_notes.append((*row, found))
            continue
        report.added += 1
        guid = note.guid if note.guid and note.guid not in known.by_guid else secrets.token_urlsafe(8)
        placed[note.id] = note_ids.take(note.id)
        fresh_notes.add(placed[note.id])
        batch.notes.append((*row, guid, placed[note.id]))
        known.by_guid[guid] = placed[note.id]
        if package.unique and (key := known.key(notetype["id"], fields[0])):
            known.by_field.setdefault(key, placed[note.id])
    check()

    existing = {
        (note, side): (i, reps)
        for i, note, side, reps in db.execute("SELECT id, note_id, side, reps FROM cards")
        if note in before
    }
    decks = _Decks(db, batch)
    card_ids = _Ids(db, "cards")
    position = db.execute("SELECT COALESCE(MAX(due), 0) FROM cards WHERE kind=0").fetchone()[0]
    cards = [card for card in package.cards if card.note_id in placed]
    if not keep:
        # Novos primeiro, na ordem em que estavam; depois os que já tinham sido estudados.
        cards.sort(key=lambda card: (card.kind != 0, card.due if card.kind == 0 else card.id, card.side))
    reviewed: dict[int, int] = {}  # cartão do pacote -> cartão do app que recebe o histórico
    for index, card in enumerate(cards):
        if not keep:
            card = Card(card.id, card.note_id, card.side, card.deck_id, due=position + index + 1)
        note_id = placed[card.note_id]
        if match := existing.get((note_id, card.side)):
            if keep and card.reps > match[1]:  # vale o progresso mais adiantado
                batch.changed_cards.append((*_schedule(card), match[0]))
                reviewed[card.id] = match[0]
            continue
        reviewed[card.id] = card_ids.take(card.id)
        deck = decks.find(options.deck or package.decks.get(card.deck_id, ""))
        batch.cards.append((*_schedule(card), reviewed[card.id], note_id, card.side, deck))
    report.cards, report.decks = len(batch.cards), decks.names
    check()

    if keep:
        review_ids = _Ids(db, "reviews")
        updated = {i for *_, i in batch.changed_cards}
        history = {i for i, card in db.execute("SELECT id, card_id FROM reviews") if card in updated}
        for i, card, *rest in package.reviews:
            target = reviewed.get(card)
            if target is not None and not (target in updated and i in history):
                batch.reviews.append((review_ids.near(i), target, *rest))
    batch.notetypes = [
        (i, notetypes[i]["name"], json.dumps(notetypes[i], ensure_ascii=False)) for i in {*fresh, *used_types}
    ]
    return batch


def _complete(
    db: sqlite3.Connection, notetypes: dict[int, dict], note_id: int, fields: list[str | None], tags: str | None
) -> tuple[list[str | None], str]:
    """Preenche o que o arquivo não trouxe com o que a nota já tinha."""
    names = ("kind", "notetype_id", "fields", "front", "back", "tags")
    row = db.execute(f"SELECT {', '.join(names)} FROM notes WHERE id=?", (note_id,)).fetchone()
    if row is None:  # criada agora, por este mesmo arquivo
        return fields, tags or ""
    note = dict(zip(names, row))
    _, current = content(note, notetypes)
    current += [""] * (len(fields) - len(current))
    merged = [current[i] if value is None else value for i, value in enumerate(fields)]
    return merged, note["tags"] if tags is None else tags


def _rename_in_notetype(notetype: dict, renamed: dict[str, str]) -> dict:
    templates = [
        {**t, "qfmt": media.rename(t["qfmt"], renamed), "afmt": media.rename(t["afmt"], renamed)}
        for t in notetype["tmpls"]
    ]
    return {**notetype, "css": media.rename(notetype["css"], renamed), "tmpls": templates}


class _Decks:
    """Baralhos do app por nome, criando os que faltam e os níveis acima deles."""

    def __init__(self, db: sqlite3.Connection, batch: _Batch):
        self._ids, self._batch = _Ids(db, "decks"), batch
        self._by_name = {name.casefold(): i for i, name in db.execute("SELECT id, name FROM decks")}
        self._found: dict[str, int] = {}
        self.names: list[str] = []

    def find(self, name: str) -> int:
        if name not in self._found:
            clean = "::".join(part.strip() for part in name.split("::") if part.strip()) or "Padrão"
            self._found[name] = self._create(clean)
            self.names.append(clean)
        return self._found[name]

    def _create(self, name: str) -> int:
        key = name.casefold()
        if key not in self._by_name:
            if "::" in name:
                self._create(name.rsplit("::", 1)[0])
            self._by_name[key] = self._ids.take()
            self._batch.decks.append((self._by_name[key], name))
        return self._by_name[key]
