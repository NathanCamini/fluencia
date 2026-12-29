"""Exportação no formato do Anki: pacote .apkg e texto .csv."""

import csv
import hashlib
import json
import re
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from .markup import to_html
from .srs import Kind, Options, day_start, study_day

FIELDS = ("Frente", "Verso")
CSS = """.card { font-family: arial; font-size: 20px; line-height: 1.5; text-align: center; }
s { opacity: 0.6; }"""
FORWARD = {
    "name": "Cartão 1",
    "front": "{{Frente}}",
    "back": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Verso}}",
}
BACKWARD = {
    "name": "Cartão 2",
    "front": "{{Verso}}",
    "back": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Frente}}",
}
# Os números são fixos para que exportar de novo não crie outro tipo de nota no Anki.
MODELS = {
    "basic": {"id": 1767000000001, "name": "Fluencia", "templates": [FORWARD]},
    "reversed": {"id": 1767000000002, "name": "Fluencia (e invertido)", "templates": [FORWARD, BACKWARD]},
}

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


def _model(model: dict, now: int) -> dict:
    return {
        "id": model["id"],
        "name": model["name"],
        "type": 0,
        "mod": now,
        "usn": -1,
        "sortf": 0,
        "did": None,
        "tmpls": [
            {
                "name": t["name"], "ord": i, "qfmt": t["front"], "afmt": t["back"],
                "bqfmt": "", "bafmt": "", "did": None,
            }
            for i, t in enumerate(model["templates"])
        ],
        "flds": [
            {"name": name, "ord": i, "sticky": False, "rtl": False, "font": "Arial", "size": 20}
            for i, name in enumerate(FIELDS)
        ],
        "css": CSS,
        "latexPre": "\\documentclass[12pt]{article}\n\\begin{document}\n",
        "latexPost": "\\end{document}",
        "req": [[i, "any", [i]] for i in range(len(model["templates"]))],
        "tags": [],
        "vers": [],
    }  # fmt: skip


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


def _checksum(field: str) -> int:
    text = re.sub(r"<[^>]*>", "", field)
    return int(hashlib.sha1(text.encode()).hexdigest()[:8], 16)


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
    models = {str(m["id"]): _model(m, now) for m in MODELS.values()}
    settings = {
        "nextPos": len(rows["cards"]) + 1, "estTimes": True, "activeDecks": [1], "sortType": "noteFld",
        "sortBackwards": False, "addToCur": True, "curDeck": 1, "newSpread": 0, "dueCounts": True,
        "collapseTime": 1200, "timeLim": 0, "schedVer": 2, "curModel": str(MODELS["basic"]["id"]),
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
            front, back = to_html(note["front"]), to_html(note["back"])
            tags = f" {note['tags']} " if note["tags"] else ""
            db.execute(
                "INSERT INTO notes VALUES (?,?,?,?,-1,?,?,?,?,0,'')",
                (
                    note["id"], note["guid"], MODELS[note["kind"]]["id"], note["modified_at"],
                    tags, f"{front}\x1f{back}", re.sub(r"<[^>]*>", "", front), _checksum(front),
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
                    round(r["ease"] * 1000), r["duration_ms"], {0: 0, 1: 0, 2: 1, 3: 2}[r["kind"]],
                )
                for r in rows["reviews"]
            ],  # fmt: skip
        )
        db.commit()
        db.close()
        partial = path.with_suffix(".tmp")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as package:
            package.write(file, "collection.anki2")
            package.writestr("media", "{}")
        partial.replace(path)


def write_csv(rows: dict[str, list[dict]], path: Path) -> None:
    """Texto que o Anki importa sem configuração, com baralho e etiquetas em colunas.

    Não cita o tipo de nota, que tem outro nome em cada idioma do Anki: serve qualquer um de frente e
    verso. Por isso, a nota "e invertido" vira duas linhas.
    """
    decks = {d["id"]: d["name"] for d in rows["decks"]}
    note_deck = {c["note_id"]: decks[c["deck_id"]] for c in reversed(rows["cards"])}
    # Sem "#columns": com ele, o Anki casa as colunas pelo nome do campo, que muda conforme o idioma.
    headers = ("separator:Comma", "html:true", "deck column:3", "tags column:4", "guid column:5")
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.writelines(f"#{header}\n" for header in headers)
        writer = csv.writer(file, quoting=csv.QUOTE_ALL, lineterminator="\n")
        for note in rows["notes"]:
            deck, sides = note_deck[note["id"]], (to_html(note["front"]), to_html(note["back"]))
            writer.writerow((*sides, deck, note["tags"], note["guid"]))
            if note["kind"] == "reversed":
                writer.writerow((*reversed(sides), deck, note["tags"], f"{note['guid']}-2"))
