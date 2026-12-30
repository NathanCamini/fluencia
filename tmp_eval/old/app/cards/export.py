"""Exportação no formato do Anki: pacote .apkg e texto .csv."""

import csv
import hashlib
import json
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from . import media
from .notetypes import IMPORTED, content, strip_html
from .srs import Kind, Options, day_start, study_day

SCHEMA = """
CREATE TABLE col (id integer primary key, crt integer not null, mod integer not null, scm integer not null,
  ver integer not null, dty integer not null, usn integer not null, ls integer not null, conf text not null,
  models text not null, decks text not null, dconf text not null, tags text not null);
CREATE TABLE notes (id integer primary key, guid text not null, mid integer not null, mod integer not null,
  usn integer not null, tags text not null, flds text not null, sfld integer not null, csum integer not null,
  flags integer not null, data text not null);
CREATE TABLE cards (id integer primary key, nid integer not null, did integer not null, ord integer not null,
  mod integer not null, usn integer not null, type integer not null, queue integer not null, due integer not null,
  ivl integer not null, factor integer not null, reps integer not null, lapses integer not null,
  left integer not null, odue integer not null, odid integer not null, flags integer not null, data text not null);
CREATE TABLE revlog (id integer primary key, cid integer not null, usn integer not null, ease integer not null,
  ivl integer not null, lastIvl integer not null, factor integer not null, time integer not null,
  type integer not null);
CREATE TABLE graves (usn integer not null, oid integer not null, type integer not null);
CREATE INDEX ix_notes_usn on notes (usn);
CREATE INDEX ix_cards_usn on cards (usn);
CREATE INDEX ix_revlog_usn on revlog (usn);
CREATE INDEX ix_cards_nid on cards (nid);
CREATE INDEX ix_cards_sched on cards (did, queue, due);
CREATE INDEX ix_revlog_cid on revlog (cid);
CREATE INDEX ix_notes_csum on notes (csum);
"""


def _deck(deck_id: int, name: str, config: int, now: int) -> dict:
    return {
        "id": deck_id, "name": name, "conf": config, "mod": now, "usn": -1, "desc": "", "dyn": 0,
        "collapsed": False, "browserCollapsed": False, "extendNew": 0, "extendRev": 0,
        "newToday": [0, 0], "revToday": [0, 0], "lrnToday": [0, 0], "timeToday": [0, 0],
    }  # fmt: skip


def _config(config_id: int, name: str, options: Options, now: int) -> dict:
    return {
        "id": config_id, "name": name, "mod": now, "usn": -1, "maxTaken": 60, "timer": 0,
        "autoplay": True, "replayq": True, "dyn": False,
        "new": {
            "delays": list(options.learning_steps), "initialFactor": round(options.starting_ease * 1000),
            "ints": [options.graduating_interval, options.easy_interval, 0], "order": 1,
            "perDay": options.new_per_day, "bury": False,
        },
        "rev": {
            "perDay": options.reviews_per_day, "ease4": options.easy_bonus, "ivlFct": options.interval_factor,
            "maxIvl": options.maximum_interval, "hardFactor": options.hard_factor, "bury": False,
        },
        "lapse": {
            "delays": list(options.relearning_steps), "mult": options.lapse_factor,
            "minInt": options.minimum_interval, "leechFails": options.leech_threshold,
            "leechAction": 0 if options.suspend_leeches else 1,
        },
    }  # fmt: skip


def _checksum(text: str) -> int:
    return int(hashlib.sha1(text.encode()).hexdigest()[:8], 16)


def _types_and_fields(rows: dict) -> tuple[dict[int, dict], dict[int, tuple[dict, list[str]]]]:
    """Tipos de nota usados e o conteúdo de cada nota."""
    notes = {note["id"]: content(note, rows["notetypes"]) for note in rows["notes"]}
    return {notetype["id"]: notetype for notetype, _ in notes.values()}, notes


def _card_row(card: dict, steps: int, first_day: int, now: int) -> tuple:
    kind = Kind(card["kind"])
    learning = kind in (Kind.LEARNING, Kind.RELEARNING)
    due = card["due"] - first_day if kind is Kind.REVIEW else card["due"]
    queue = -1 if card["suspended"] else {0: 0, 1: 1, 2: 2, 3: 1}[kind]
    return (
        card["id"], card["note_id"], card["deck_id"], card["side"], now, -1, int(kind), queue, due,
        card["interval"], round(card["ease"] * 1000), card["reps"], card["lapses"],
        max(1, steps - card["step"]) if learning else 0, 0, 0, 0, "",
    )  # fmt: skip


def write_apkg(rows: dict[str, list[dict]], path: Path) -> None:
    """Pacote com baralhos, opções, notas, etiquetas, agendamento e revisões."""
    now = int(time.time())
    first_day = study_day(now) - 1
    if rows["cards"]:
        due = [c["due"] - c["interval"] for c in rows["cards"] if c["kind"] == Kind.REVIEW]
        first_day = min([first_day, *due])
    options = {d["id"]: Options.load(json.loads(d["options"])) for d in rows["decks"]}
    decks = {"1": _deck(1, "Default", 1, now)}
    configs = {"1": _config(1, "Default", Options(), now)}
    for deck in rows["decks"]:
        custom = options[deck["id"]] != Options()
        if custom:
            configs[str(deck["id"])] = _config(deck["id"], deck["name"], options[deck["id"]], now)
        decks[str(deck["id"])] = _deck(deck["id"], deck["name"], deck["id"] if custom else 1, now)
    types, notes = _types_and_fields(rows)
    models = {str(i): notetype for i, notetype in types.items()}
    settings = {
        "nextPos": len(rows["cards"]) + 1, "estTimes": True, "activeDecks": [1], "sortType": "noteFld",
        "sortBackwards": False, "addToCur": True, "curDeck": 1, "newSpread": 0, "dueCounts": True,
        "collapseTime": 1200, "timeLim": 0, "schedVer": 2, "curModel": next(iter(models)),
    }  # fmt: skip

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        file = Path(folder) / "collection.anki2"
        db = sqlite3.connect(file)
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO col VALUES (1,?,?,?,11,0,0,0,?,?,?,?,'{}')",
            (
                int(day_start(first_day)), now * 1000, now * 1000,
                *(json.dumps(v, ensure_ascii=False) for v in (settings, models, decks, configs)),
            ),  # fmt: skip
        )
        for note in rows["notes"]:
            notetype, fields = notes[note["id"]]
            sort = strip_html(fields[min(notetype.get("sortf") or 0, len(fields) - 1)])
            tags = f" {note['tags']} " if note["tags"] else ""
            db.execute(
                "INSERT INTO notes VALUES (?,?,?,?,-1,?,?,?,?,0,'')",
                (
                    note["id"], note["guid"], notetype["id"], note["modified_at"],
                    tags, "\x1f".join(fields), sort, _checksum(strip_html(fields[0])),
                ),  # fmt: skip
            )
        for card in rows["cards"]:
            deck = options[card["deck_id"]]
            steps = deck.relearning_steps if card["kind"] == Kind.RELEARNING else deck.learning_steps
            db.execute(
                f"INSERT INTO cards VALUES ({','.join('?' * 18)})",
                _card_row(card, len(steps), first_day, now),
            )
        db.executemany(
            "INSERT INTO revlog VALUES (?,?,-1,?,?,?,?,?,?)",
            [
                (
                    r["id"], r["card_id"], r["rating"], r["interval"], r["last_interval"],
                    round(r["ease"] * 1000), r["duration_ms"], max(0, r["kind"] - 1),
                )
                for r in rows["reviews"]
            ],  # fmt: skip
        )
        db.commit()
        db.close()
        used = media.used_names(types.values(), (value for _, fields in notes.values() for value in fields))
        files = [found for name in sorted(used) if (found := media.path_of(name))]
        partial = path.with_suffix(".tmp")
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as package:
                package.write(file, "collection.anki2")
                package.writestr("media", json.dumps({str(i): f.name for i, f in enumerate(files)}))
                for i, found in enumerate(files):
                    package.write(found, str(i), zipfile.ZIP_STORED)  # áudio e imagem já vêm comprimidos
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)


def write_csv(rows: dict[str, list[dict]], path: Path) -> None:
    """Texto que o Anki importa sem configuração, com baralho e etiquetas em colunas.

    Só com notas simples, não cita o tipo, que tem outro nome em cada idioma do Anki: serve qualquer um de
    frente e verso. Por isso, a nota "e invertido" vira duas linhas. Com notas importadas, cada linha diz seu
    tipo, no mesmo formato da exportação do Anki.
    """
    decks = {d["id"]: d["name"] for d in rows["decks"]}
    note_deck = {c["note_id"]: decks[c["deck_id"]] for c in reversed(rows["cards"])}
    _, notes = _types_and_fields(rows)
    simple = all(note["kind"] != IMPORTED for note in rows["notes"])
    if simple:
        # Sem "#columns": com ele, o Anki casa as colunas pelo nome do campo, que muda conforme o idioma.
        headers = ("separator:Comma", "html:true", "deck column:3", "tags column:4", "guid column:5")
    else:
        headers = (
            "separator:Comma", "html:true", "guid column:1", "notetype column:2", "deck column:3", "tags column:4",
        )  # fmt: skip
    width = max(len(fields) for _, fields in notes.values())
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.writelines(f"#{header}\n" for header in headers)
        writer = csv.writer(file, quoting=csv.QUOTE_ALL, lineterminator="\n")
        for note in rows["notes"]:
            deck, (notetype, fields) = note_deck[note["id"]], notes[note["id"]]
            if not simple:
                blank = [""] * (width - len(fields))
                writer.writerow((note["guid"], notetype["name"], deck, note["tags"], *fields, *blank))
                continue
            writer.writerow((*fields, deck, note["tags"], note["guid"]))
            if note["kind"] == "reversed":
                writer.writerow((*reversed(fields), deck, note["tags"], f"{note['guid']}-2"))
