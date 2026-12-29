import json
import re
import secrets
import sqlite3
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass

from .markup import plain
from .media import used_names
from .notetypes import BUILTIN, IMPORTED, content, summary
from .render import Faces, card_numbers, faces
from .srs import LEARN_AHEAD, Kind, Options, Outcome, Rating, Schedule, Scheduler, day_start, study_day

KINDS = {"basic": 1, "reversed": 2}  # notas criadas no app e quantos cartões geram

STATES = {
    "new": "c.kind = 0",
    "learn": "c.kind IN (1, 3)",
    "review": "c.kind = 2",
    "suspended": "c.suspended = 1",
    "buried": "c.buried_until > :today",
    "due": "c.suspended = 0 AND c.buried_until <= :today AND ("
    "(c.kind IN (1, 3) AND c.due < :tomorrow) OR (c.kind = 2 AND c.due <= :today))",
}
STATE_NAMES = {
    "novo": "new",
    "aprender": "learn",
    "revisar": "review",
    "suspenso": "suspended",
    "enterrado": "buried",
    "vence": "due",
}
ACTIVE = "c.suspended = 0 AND c.buried_until <= :today"


@dataclass
class Counts:
    new: int = 0
    learning: int = 0
    review: int = 0

    @property
    def total(self) -> int:
        return self.new + self.learning + self.review


class DeckNameTaken(Exception):
    pass


def split_tags(text: str) -> list[str]:
    """Etiquetas separadas por espaço ou vírgula, sem repetição, como no Anki."""
    return list(dict.fromkeys(tag for tag in re.split(r"[\s,]+", text) if tag))


def _schedule(row: sqlite3.Row) -> Schedule:
    return Schedule(
        Kind(row["kind"]), row["due"], row["interval"], row["ease"], row["step"], row["reps"], row["lapses"]
    )


class CardStore:
    """Baralhos, notas, cartões e revisões, usados na thread que abriu a conexão."""

    def __init__(self, connection: sqlite3.Connection):
        self._db = connection
        self._undo: list[tuple[sqlite3.Row, int | None, str | None]] = []
        self._notetypes: dict[int, dict] | None = None

    # ---------- baralhos ----------

    def decks(self) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT d.*, COUNT(c.id) AS cards FROM decks d LEFT JOIN cards c ON c.deck_id = d.id"
            " GROUP BY d.id ORDER BY d.name COLLATE NOCASE"
        ).fetchall()

    def deck(self, deck_id: int) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM decks WHERE id=?", (deck_id,)).fetchone()

    def deck_named(self, name: str) -> int:
        """Baralho com esse nome, criado se ainda não existir. "::" separa os níveis, como no Anki."""
        name = "::".join(part.strip() for part in name.split("::") if part.strip()) or "Padrão"
        row = self._db.execute("SELECT id FROM decks WHERE name=? COLLATE NOCASE", (name,)).fetchone()
        if row:
            return row["id"]
        if "::" in name:
            self.deck_named(name.rsplit("::", 1)[0])
        deck_id = self._new_id("decks")
        self._db.execute("INSERT INTO decks (id, name, options) VALUES (?, ?, '{}')", (deck_id, name))
        return deck_id

    def rename_deck(self, deck_id: int, name: str) -> None:
        name = "::".join(part.strip() for part in name.split("::") if part.strip())
        old = self.deck(deck_id)["name"]
        taken = self._db.execute(
            "SELECT 1 FROM decks WHERE name=? COLLATE NOCASE AND id<>?", (name, deck_id)
        ).fetchone()
        if not name or taken or name.casefold().startswith(f"{old}::".casefold()):
            raise DeckNameTaken
        family = self.family(deck_id)
        if "::" in name:
            self.deck_named(name.rsplit("::", 1)[0])
        with self._db:
            self._db.execute("BEGIN")
            for member in family:
                suffix = self.deck(member)["name"][len(old) :]
                self._db.execute("UPDATE decks SET name=? WHERE id=?", (name + suffix, member))

    def delete_deck(self, deck_id: int) -> None:
        """Apaga o baralho, os níveis abaixo dele e os cartões."""
        family = self.family(deck_id)
        with self._db:
            self._db.execute("BEGIN")
            self._db.executemany("DELETE FROM cards WHERE deck_id=?", [(d,) for d in family])
            self._db.executemany("DELETE FROM decks WHERE id=?", [(d,) for d in family])
            self._drop_empty_notes()
        self._undo.clear()

    def family(self, deck_id: int) -> list[int]:
        """O baralho e os que ficam dentro dele."""
        name = self.deck(deck_id)["name"].casefold()
        return [d["id"] for d in self.decks() if f"{d['name']}::".casefold().startswith(f"{name}::")]

    def options(self, deck_id: int) -> Options:
        return Options.load(json.loads(self.deck(deck_id)["options"]))

    def set_options(self, deck_id: int, options: Options) -> None:
        self._db.execute("UPDATE decks SET options=? WHERE id=?", (json.dumps(asdict(options)), deck_id))

    # ---------- notas ----------

    def add_note(
        self, deck_id: int, front: str, back: str, tags: Iterable[str] = (), kind: str = "basic"
    ) -> int:
        note_id, now = self._new_id("notes"), int(time.time())
        with self._db:
            self._db.execute("BEGIN")
            self._db.execute(
                "INSERT INTO notes (id, guid, kind, front, back, tags, modified_at) VALUES (?,?,?,?,?,?,?)",
                (note_id, secrets.token_urlsafe(8), kind, front.strip(), back.strip(), " ".join(tags), now),
            )
            self._make_cards(note_id, deck_id, range(KINDS[kind]))
            self._db.execute("DELETE FROM cards WHERE note_id=? AND side>=?", (note_id, KINDS[kind]))
        return note_id

    def _make_cards(self, note_id: int, deck_id: int, needed: Iterable[int]) -> None:
        """Cria os lados que faltam."""
        sides = {
            row["side"] for row in self._db.execute("SELECT side FROM cards WHERE note_id=?", (note_id,))
        }
        position = self._db.execute("SELECT COALESCE(MAX(due), 0) + 1 FROM cards WHERE kind=0").fetchone()[0]
        for side in needed:
            if side not in sides:
                self._db.execute(
                    "INSERT INTO cards (id, note_id, side, deck_id, due) VALUES (?,?,?,?,?)",
                    (self._new_id("cards"), note_id, side, deck_id, position),
                )

    def update_note(self, note_id: int, front: str, back: str, tags: Iterable[str], kind: str) -> None:
        with self._db:
            self._db.execute("BEGIN")
            self._db.execute(
                "UPDATE notes SET front=?, back=?, tags=?, kind=?, modified_at=? WHERE id=?",
                (front.strip(), back.strip(), " ".join(tags), kind, int(time.time()), note_id),
            )
            self._make_cards(note_id, self._deck_of(note_id), range(KINDS[kind]))
            self._db.execute("DELETE FROM cards WHERE note_id=? AND side>=?", (note_id, KINDS[kind]))

    def update_fields(self, note_id: int, fields: list[str], tags: Iterable[str]) -> None:
        """Grava uma nota importada. Como no Anki, cria os cartões novos e mantém os que já existem."""
        tags = " ".join(tags)
        notetype, _ = content(self.note(note_id), self.notetypes)
        with self._db:
            self._db.execute("BEGIN")
            self._db.execute(
                "UPDATE notes SET fields=?, front=?, back=?, tags=?, modified_at=? WHERE id=?",
                (json.dumps(fields, ensure_ascii=False), *summary(fields), tags, int(time.time()), note_id),
            )
            self._make_cards(note_id, self._deck_of(note_id), card_numbers(notetype, fields, tags))

    def card_count(self, note_id: int) -> int:
        return self._db.execute("SELECT COUNT(*) FROM cards WHERE note_id=?", (note_id,)).fetchone()[0]

    def _deck_of(self, note_id: int) -> int:
        return self._db.execute("SELECT deck_id FROM cards WHERE note_id=?", (note_id,)).fetchone()[0]

    @property
    def notetypes(self) -> dict[int, dict]:
        """Tipos de nota do app e os importados."""
        if self._notetypes is None:
            rows = self._db.execute("SELECT id, data FROM notetypes")
            builtin = {notetype["id"]: notetype for notetype in BUILTIN.values()}
            self._notetypes = builtin | {row["id"]: json.loads(row["data"]) for row in rows}
        return self._notetypes

    def refresh(self) -> None:
        """Depois de uma importação, que grava por outra conexão."""
        self._notetypes = None
        self._undo.clear()

    def content(self, note_id: int) -> tuple[dict, list[str]]:
        """Tipo de nota e campos em HTML."""
        return content(self.note(note_id), self.notetypes)

    def faces(self, card: sqlite3.Row) -> Faces:
        """Frente e verso montados pelo modelo do cartão."""
        notetype, fields = self.content(card["note_id"])
        return faces(notetype, fields, card["side"], card["deck"], card["tags"])

    def used_media(self) -> set[str]:
        rows = self._db.execute("SELECT fields FROM notes WHERE kind=?", (IMPORTED,))
        fields = (value for row in rows for value in json.loads(row["fields"]))
        return used_names(self.notetypes.values(), fields)

    def note(self, note_id: int) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()

    def has_front(self, deck_id: int, front: str) -> bool:
        """Já existe uma nota com essa frente no baralho."""
        return bool(
            self._db.execute(
                "SELECT 1 FROM notes n JOIN cards c ON c.note_id = n.id WHERE c.deck_id=? AND n.front=?",
                (deck_id, front.strip()),
            ).fetchone()
        )

    def tags(self) -> list[str]:
        rows = self._db.execute("SELECT DISTINCT tags FROM notes").fetchall()
        return sorted({tag for row in rows for tag in row["tags"].split()}, key=str.casefold)

    def delete_notes(self, card_ids: list[int]) -> int:
        """Apaga as notas dos cartões, com todos os lados. Retorna quantas eram."""
        notes = {self.card(card_id)["note_id"] for card_id in card_ids}
        with self._db:
            self._db.execute("BEGIN")
            self._db.executemany("DELETE FROM notes WHERE id=?", [(n,) for n in notes])
        self._undo.clear()
        return len(notes)

    def _drop_empty_notes(self) -> None:
        self._db.execute("DELETE FROM notes WHERE id NOT IN (SELECT note_id FROM cards)")

    # ---------- cartões ----------

    def card(self, card_id: int) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT c.*, n.front, n.back, n.tags, n.kind AS note_kind, d.name AS deck"
            " FROM cards c JOIN notes n ON n.id = c.note_id JOIN decks d ON d.id = c.deck_id WHERE c.id=?",
            (card_id,),
        ).fetchone()

    def search(self, query: str) -> list[sqlite3.Row]:
        """Busca com a sintaxe do Anki: palavras, "frases", deck:, tag:, is: e - para excluir."""
        now = time.time()
        values: dict = {"today": study_day(now), "tomorrow": day_start(study_day(now) + 1)}
        conditions = ["1"]
        for i, (minus, field, quoted, word) in enumerate(
            re.findall(r'(-?)(?:(\w+):)?(?:"([^"]*)"|([^\s"]+))', query)
        ):
            text, key = (quoted or word).strip(), f"v{i}"
            if field in ("deck", "baralho"):
                condition = f"(d.name LIKE :{key} ESCAPE '\\' OR d.name LIKE :{key} || '::%' ESCAPE '\\')"
                values[key] = self._like(text)
            elif field in ("tag", "etiqueta"):
                condition = f"' ' || n.tags || ' ' LIKE :{key} ESCAPE '\\'"
                values[key] = f"% {self._like(text)} %"
            elif field == "is":
                condition = STATES.get(STATE_NAMES.get(text.lower(), text.lower()), "0")
            else:
                condition = f"(n.front LIKE :{key} ESCAPE '\\' OR n.back LIKE :{key} ESCAPE '\\')"
                values[key] = f"%{self._like(f'{field}:{text}' if field else text)}%"
            conditions.append(f"NOT ({condition})" if minus else f"({condition})")
        return self._db.execute(
            "SELECT c.*, n.front, n.back, n.tags, n.kind AS note_kind, d.name AS deck"
            " FROM cards c JOIN notes n ON n.id = c.note_id JOIN decks d ON d.id = c.deck_id"
            f" WHERE {' AND '.join(conditions)} ORDER BY n.id DESC, c.side",
            values,
        ).fetchall()

    @staticmethod
    def _like(text: str) -> str:
        return re.sub(r"([%_\\])", r"\\\1", text).replace("*", "%")

    def set_suspended(self, card_ids: list[int], suspended: bool) -> None:
        self._db.executemany(
            "UPDATE cards SET suspended=?, buried_until=0 WHERE id=?", [(suspended, c) for c in card_ids]
        )

    def move(self, card_ids: list[int], deck_id: int) -> None:
        self._db.executemany("UPDATE cards SET deck_id=? WHERE id=?", [(deck_id, c) for c in card_ids])

    def move_note(self, note_id: int, deck_id: int) -> None:
        self._db.execute("UPDATE cards SET deck_id=? WHERE note_id=?", (deck_id, note_id))

    def reset(self, card_ids: list[int]) -> None:
        """Volta os cartões ao estado de novos, no fim da fila."""
        position = self._db.execute("SELECT COALESCE(MAX(due), 0) + 1 FROM cards WHERE kind=0").fetchone()[0]
        self._db.executemany(
            "UPDATE cards SET kind=0, due=?, interval=0, ease=0, step=0, reps=0, lapses=0, suspended=0,"
            " buried_until=0 WHERE id=?",
            [(position + i, c) for i, c in enumerate(card_ids)],
        )

    def change_tag(self, card_ids: list[int], tag: str, add: bool) -> None:
        now = int(time.time())
        for note_id in {self.card(card_id)["note_id"] for card_id in card_ids}:
            tags = [t for t in self.note(note_id)["tags"].split() if t.casefold() != tag.casefold()]
            tags += [tag] if add else []
            self._db.execute("UPDATE notes SET tags=?, modified_at=? WHERE id=?", (" ".join(tags), now, note_id))

    # ---------- estudo ----------

    def _available(self, deck_id: int, today: int) -> Counts:
        """Cartões de um baralho, sem os níveis abaixo, já com os limites do dia."""
        row = self._db.execute(
            "SELECT SUM(c.kind = 0) AS new, SUM(c.kind IN (1, 3) AND c.due < :tomorrow) AS learning,"
            f" SUM(c.kind = 2 AND c.due <= :today) AS review FROM cards c WHERE c.deck_id=:deck AND {ACTIVE}",
            {"deck": deck_id, "today": today, "tomorrow": day_start(today + 1)},
        ).fetchone()
        new_left, review_left = self._limits([deck_id], self.options(deck_id), today)
        review = min(row["review"] or 0, review_left)
        # Como no Anki, cartões novos também ocupam o limite de revisões.
        return Counts(min(row["new"] or 0, new_left, review_left - review), row["learning"] or 0, review)

    def _limits(self, deck_ids: list[int], options: Options, today: int) -> tuple[int, int]:
        marks = ",".join("?" * len(deck_ids))
        done = self._db.execute(
            "SELECT COALESCE(SUM(r.kind = 0), 0) AS new, COALESCE(SUM(r.kind = 2), 0) AS review"
            f" FROM reviews r JOIN cards c ON c.id = r.card_id WHERE r.day=? AND c.deck_id IN ({marks})",
            (today, *deck_ids),
        ).fetchone()
        return (
            max(0, options.new_per_day - done["new"]),
            max(0, options.reviews_per_day - done["review"] - done["new"]),
        )

    def counts(self, deck_id: int, now: float | None = None) -> Counts:
        """Contadores do dia: novos, a aprender e a revisar, incluindo os níveis abaixo."""
        today = study_day(now or time.time())
        family = self.family(deck_id)
        parts = [self._available(member, today) for member in family]
        new_left, review_left = self._limits(family, self.options(deck_id), today)
        review = min(sum(p.review for p in parts), review_left)
        new = min(sum(p.new for p in parts), new_left, review_left - review)
        return Counts(new, sum(p.learning for p in parts), review)

    def next_card(self, deck_id: int, now: float | None = None) -> sqlite3.Row | None:
        """Próximo cartão: aprendizagem vencida, depois revisões com os novos distribuídos entre elas."""
        now = now or time.time()
        today = study_day(now)
        counts = self.counts(deck_id, now)
        open_decks = [
            (member, self._available(member, today)) for member in self.family(deck_id)
        ]
        everywhere = [member for member, _ in open_decks]
        if row := self._first("c.kind IN (1, 3) AND c.due <= :now", "c.due", everywhere, now):
            return row
        if counts.new or counts.review:
            ratio = (counts.new + counts.review) / counts.new if counts.new else 0
            answered = self._db.execute("SELECT COUNT(*) FROM reviews WHERE day=?", (today,)).fetchone()[0]
            if counts.new and (not counts.review or answered % max(1, round(ratio)) == 0):
                decks = [member for member, part in open_decks if part.new]
                if row := self._first("c.kind = 0", "c.due, c.side", decks, now):
                    return row
            decks = [member for member, part in open_decks if part.review]
            order = f"c.due, (c.id * 7919 + {today}) % 1009"  # mistura os do mesmo dia, sem mudar a cada consulta
            if row := self._first("c.kind = 2 AND c.due <= :today", order, decks, now):
                return row
        # Sem mais nada, adianta a aprendizagem que vence nos próximos minutos.
        return self._first(f"c.kind IN (1, 3) AND c.due <= :now + {LEARN_AHEAD}", "c.due", everywhere, now)

    def _first(self, condition: str, order: str, decks: list[int], now: float) -> sqlite3.Row | None:
        if not decks:
            return None
        row = self._db.execute(
            f"SELECT c.id FROM cards c WHERE {ACTIVE} AND {condition}"
            f" AND c.deck_id IN ({','.join(map(str, decks))}) ORDER BY {order} LIMIT 1",
            {"now": now, "today": study_day(now)},
        ).fetchone()
        return self.card(row["id"]) if row else None

    def outcomes(self, card: sqlite3.Row, now: float | None = None) -> dict[Rating, Outcome]:
        seed = card["id"] + card["reps"]
        return Scheduler(self.options(card["deck_id"]), now or time.time(), seed).outcomes(_schedule(card))

    def answer(self, card: sqlite3.Row, rating: Rating, seconds: float, now: float | None = None) -> bool:
        """Registra a resposta. Retorna se o cartão virou "leech", difícil demais de lembrar."""
        now = now or time.time()
        outcome = self.outcomes(card, now)[rating]
        after = outcome.schedule
        review_id = self._new_id("reviews")
        tags = self.note(card["note_id"])["tags"]
        with self._db:
            self._db.execute("BEGIN")
            self._db.execute(
                "UPDATE cards SET kind=?, due=?, interval=?, ease=?, step=?, reps=?, lapses=? WHERE id=?",
                (after.kind, after.due, after.interval, after.ease, after.step, after.reps, after.lapses, card["id"]),
            )
            self._db.execute(
                "INSERT INTO reviews (id, card_id, day, rating, kind, interval, last_interval, ease, duration_ms)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    review_id,
                    card["id"],
                    study_day(now),
                    rating,
                    card["kind"],
                    -outcome.delay if after.learning else after.interval,  # segundos ficam negativos, como no Anki
                    card["interval"],
                    after.ease,
                    int(min(seconds, 60) * 1000),
                ),
            )
        self._undo.append((card, review_id, tags))
        if outcome.leech:
            self.change_tag([card["id"]], "leech", add=True)
            if self.options(card["deck_id"]).suspend_leeches:
                self.set_suspended([card["id"]], True)
        return outcome.leech

    def bury(self, card: sqlite3.Row) -> None:
        """Esconde a nota até amanhã."""
        self._undo.append((card, None, None))
        self._db.execute(
            "UPDATE cards SET buried_until=? WHERE note_id=?", (study_day(time.time()) + 1, card["note_id"])
        )

    def suspend(self, card: sqlite3.Row) -> None:
        self._undo.append((card, None, None))
        self.set_suspended([card["id"]], True)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    def undo(self) -> int | None:
        """Desfaz a última ação do estudo e devolve o cartão."""
        while self._undo:
            card, review_id, tags = self._undo.pop()
            if self.card(card["id"]) is None:
                continue
            columns = ("kind", "due", "interval", "ease", "step", "reps", "lapses", "suspended", "buried_until")
            self._db.execute(
                f"UPDATE cards SET {', '.join(f'{c}=?' for c in columns)} WHERE id=?",
                (*(card[c] for c in columns), card["id"]),
            )
            self._db.execute("UPDATE cards SET buried_until=? WHERE note_id=?", (card["buried_until"], card["note_id"]))
            if review_id is not None:
                self._db.execute("DELETE FROM reviews WHERE id=?", (review_id,))
                self._db.execute("UPDATE notes SET tags=? WHERE id=?", (tags, card["note_id"]))
            return card["id"]
        return None

    def studied_today(self) -> tuple[int, int]:
        """Respostas e segundos de estudo de hoje."""
        row = self._db.execute(
            "SELECT COUNT(*), COALESCE(SUM(duration_ms), 0) FROM reviews WHERE day=? AND rating>0",
            (study_day(time.time()),),
        ).fetchone()
        return row[0], row[1] // 1000

    # ---------- exportação ----------

    def export_rows(self, deck_id: int | None) -> dict[str, list[dict]]:
        """Tudo o que pertence a um baralho, ou a todos, pronto para outra thread."""
        decks = [dict(d) for d in self.decks()]
        if deck_id is not None:
            family = set(self.family(deck_id))
            decks = [d for d in decks if d["id"] in family]
        marks = ",".join(str(d["id"]) for d in decks) or "0"
        queries = {
            "cards": f"SELECT * FROM cards WHERE deck_id IN ({marks}) ORDER BY id",
            "notes": f"SELECT * FROM notes WHERE id IN (SELECT note_id FROM cards WHERE deck_id IN ({marks})) ORDER BY id",
            "reviews": "SELECT r.* FROM reviews r JOIN cards c ON c.id = r.card_id"
            f" WHERE c.deck_id IN ({marks}) ORDER BY r.id",
        }
        rows = {name: [dict(r) for r in self._db.execute(sql)] for name, sql in queries.items()}
        return {"decks": decks, "notetypes": self.notetypes, **rows}

    def link_to_anki(self, links: dict[int, int]) -> None:
        """Guarda o número que cada nota recebeu no Anki, para atualizar em vez de repetir."""
        self._db.executemany("UPDATE notes SET anki_id=? WHERE id=?", [(a, n) for n, a in links.items()])

    def _new_id(self, table: str) -> int:
        """Milissegundos atuais, como no Anki, sempre maior que o último."""
        last = self._db.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table}").fetchone()[0]
        return max(int(time.time() * 1000), last + 1)


def describe_state(card: sqlite3.Row, now: float | None = None) -> str:
    """Situação do cartão em poucas palavras."""
    today = study_day(now or time.time())
    if card["suspended"]:
        return "suspenso"
    if card["buried_until"] > today:
        return "volta amanhã"
    if card["kind"] == Kind.NEW:
        return "novo"
    if card["kind"] != Kind.REVIEW:
        return "aprendendo"
    days = card["due"] - today
    if days <= 0:
        return "revisar hoje"
    return "revisar amanhã" if days == 1 else f"revisar em {days} dias"


def title(card: sqlite3.Row) -> str:
    if card["note_kind"] == IMPORTED:
        return card["front"] or card["back"] or "(vazio)"
    return plain(card["back"] if card["side"] else card["front"]) or "(vazio)"
