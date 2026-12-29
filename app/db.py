import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id            INTEGER PRIMARY KEY,
    started_at    TEXT NOT NULL,
    ended_at      TEXT,
    topic         TEXT NOT NULL,
    language_code TEXT NOT NULL,
    language_name TEXT NOT NULL,
    feedback      TEXT,
    reviewed_at   TEXT
);
CREATE TABLE IF NOT EXISTS utterances (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    spoken_at  TEXT NOT NULL,
    text       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_utterances_session ON utterances(session_id);

CREATE TABLE IF NOT EXISTS books (
    id            INTEGER PRIMARY KEY,
    title         TEXT NOT NULL,
    language_code TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    by_paragraph  INTEGER NOT NULL DEFAULT 0,
    paragraph     INTEGER NOT NULL DEFAULT 0,
    position      INTEGER NOT NULL DEFAULT 0,
    translating   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sentences (
    book_id     INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    paragraph   INTEGER NOT NULL,
    position    INTEGER NOT NULL,
    text        TEXT NOT NULL,
    translation TEXT,
    PRIMARY KEY (book_id, paragraph, position)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS analyses (
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    text    TEXT NOT NULL,
    result  TEXT NOT NULL,
    PRIMARY KEY (book_id, text)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS decks (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    options TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id          INTEGER PRIMARY KEY,
    guid        TEXT NOT NULL UNIQUE,
    kind        TEXT NOT NULL,
    front       TEXT NOT NULL,
    back        TEXT NOT NULL,
    tags        TEXT NOT NULL,
    modified_at INTEGER NOT NULL,
    anki_id     INTEGER
);
CREATE TABLE IF NOT EXISTS notetypes (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cards (
    id           INTEGER PRIMARY KEY,
    note_id      INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    side         INTEGER NOT NULL,
    deck_id      INTEGER NOT NULL REFERENCES decks(id),
    kind         INTEGER NOT NULL DEFAULT 0,
    due          INTEGER NOT NULL,
    interval     INTEGER NOT NULL DEFAULT 0,
    ease         REAL NOT NULL DEFAULT 0,
    step         INTEGER NOT NULL DEFAULT 0,
    reps         INTEGER NOT NULL DEFAULT 0,
    lapses       INTEGER NOT NULL DEFAULT 0,
    suspended    INTEGER NOT NULL DEFAULT 0,
    buried_until INTEGER NOT NULL DEFAULT 0,
    UNIQUE (note_id, side)
);
CREATE INDEX IF NOT EXISTS idx_cards_deck ON cards(deck_id, kind, due);
CREATE TABLE IF NOT EXISTS reviews (
    id            INTEGER PRIMARY KEY,
    card_id       INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    day           INTEGER NOT NULL,
    rating        INTEGER NOT NULL,
    kind          INTEGER NOT NULL,
    interval      INTEGER NOT NULL,
    last_interval INTEGER NOT NULL,
    ease          REAL NOT NULL,
    duration_ms   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_day ON reviews(day);
CREATE INDEX IF NOT EXISTS idx_reviews_card ON reviews(card_id);
"""

# Colunas criadas depois da primeira versão de cada tabela
COLUMNS_ADDED = (
    ("sentences", "draft INTEGER NOT NULL DEFAULT 0"),  # tradução provisória, do modelo rápido
    ("notes", "notetype_id INTEGER REFERENCES notetypes(id)"),  # só nas notas importadas
    ("notes", "fields TEXT NOT NULL DEFAULT ''"),  # campos em HTML, como lista JSON
    ("books", "model TEXT NOT NULL DEFAULT ''"),  # IA que traduziu o livro inteiro
)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    """Usado somente pela thread principal."""

    def __init__(self, path: Path):
        self._path = path
        self._db = sqlite3.connect(path, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        for table, column in COLUMNS_ADDED:
            existing = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
            if column.split()[0] not in existing:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        # Sobras de um encerramento abrupto antes da primeira fala
        self._db.execute("DELETE FROM sessions WHERE id NOT IN (SELECT session_id FROM utterances)")

    @property
    def connection(self) -> sqlite3.Connection:
        return self._db

    @property
    def path(self) -> Path:
        return self._path

    def create_session(self, topic: str, code: str, name: str) -> int:
        return self._db.execute(
            "INSERT INTO sessions (started_at, topic, language_code, language_name) VALUES (?,?,?,?)",
            (_now(), topic, code, name),
        ).lastrowid

    def add_utterance(self, session_id: int, text: str) -> None:
        self._db.execute(
            "INSERT INTO utterances (session_id, spoken_at, text) VALUES (?,?,?)",
            (session_id, _now(), text),
        )

    def end_session(self, session_id: int) -> bool:
        """Encerra a sessão; descarta a que não teve fala. Retorna se foi salva."""
        if not self.transcript(session_id):
            self.delete_session(session_id)
            return False
        self._db.execute("UPDATE sessions SET ended_at=? WHERE id=?", (_now(), session_id))
        return True

    def save_feedback(self, session_id: int, feedback: str) -> None:
        self._db.execute(
            "UPDATE sessions SET feedback=?, reviewed_at=? WHERE id=?",
            (feedback, _now(), session_id),
        )

    def replace_transcript(self, session_id: int, lines: list[str]) -> None:
        """Grava a transcrição editada; cada linha é uma frase."""
        times = [
            row["spoken_at"]
            for row in self._db.execute(
                "SELECT spoken_at FROM utterances WHERE session_id=? ORDER BY id", (session_id,)
            )
        ]
        with self._db:
            self._db.execute("BEGIN")
            self._db.execute("DELETE FROM utterances WHERE session_id=?", (session_id,))
            self._db.executemany(
                "INSERT INTO utterances (session_id, spoken_at, text) VALUES (?,?,?)",
                [(session_id, times[min(i, len(times) - 1)], text) for i, text in enumerate(lines)],
            )

    def delete_session(self, session_id: int) -> None:
        self._db.execute("DELETE FROM sessions WHERE id=?", (session_id,))

    def sessions(self) -> list[sqlite3.Row]:
        return self._db.execute("SELECT * FROM sessions ORDER BY id DESC").fetchall()

    def session(self, session_id: int) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()

    def transcript(self, session_id: int) -> str:
        rows = self._db.execute(
            "SELECT text FROM utterances WHERE session_id=? ORDER BY id", (session_id,)
        )
        return "\n".join(row["text"] for row in rows)

    # ---------- leitura ----------

    def add_book(
        self, title: str, code: str, paragraphs: list[list[str]], translating: bool, model: str = ""
    ) -> int:
        with self._db:
            self._db.execute("BEGIN")
            book_id = self._db.execute(
                "INSERT INTO books (title, language_code, created_at, translating, model) VALUES (?,?,?,?,?)",
                (title, code, _now(), translating, model),
            ).lastrowid
            self._db.executemany(
                "INSERT INTO sentences (book_id, paragraph, position, text) VALUES (?,?,?,?)",
                [
                    (book_id, p, s, text)
                    for p, sentences in enumerate(paragraphs)
                    for s, text in enumerate(sentences)
                ],
            )
        return book_id

    def books(self) -> list[sqlite3.Row]:
        """Livros com o total de frases, as já lidas e as já traduzidas."""
        return self._db.execute(
            """
            SELECT b.*, COUNT(*) AS total, SUM(s.translation IS NOT NULL AND s.draft = 0) AS translated,
                   SUM((s.paragraph, s.position) < (b.paragraph, b.position)) AS read
            FROM books b JOIN sentences s ON s.book_id = b.id
            GROUP BY b.id ORDER BY b.id DESC
            """
        ).fetchall()

    def book(self, book_id: int) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()

    def sentences(self, book_id: int) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT paragraph, position, text, translation, draft FROM sentences WHERE book_id=?"
            " ORDER BY paragraph, position",
            (book_id,),
        ).fetchall()

    def save_reading(self, book_id: int, by_paragraph: bool, paragraph: int, position: int) -> None:
        self._db.execute(
            "UPDATE books SET by_paragraph=?, paragraph=?, position=? WHERE id=?",
            (by_paragraph, paragraph, position, book_id),
        )

    def set_translating(self, book_id: int, translating: bool) -> None:
        self._db.execute("UPDATE books SET translating=? WHERE id=?", (translating, book_id))

    def save_translation(self, book_id: int, paragraph: int, position: int, text: str, draft: bool) -> None:
        self._db.execute(
            "UPDATE sentences SET translation=?, draft=? WHERE book_id=? AND paragraph=? AND position=?",
            (text, draft, book_id, paragraph, position),
        )

    def restart_translation(self, book_id: int, model: str) -> None:
        """Marca tudo para traduzir de novo; o texto atual continua à vista até ser trocado."""
        with self._db:
            self._db.execute("BEGIN")
            self._db.execute("UPDATE sentences SET draft=1 WHERE book_id=?", (book_id,))
            self._db.execute("UPDATE books SET translating=1, model=? WHERE id=?", (model, book_id))

    def analysis(self, book_id: int, text: str) -> dict | None:
        row = self._db.execute(
            "SELECT result FROM analyses WHERE book_id=? AND text=?", (book_id, text)
        ).fetchone()
        return json.loads(row["result"]) if row else None

    def save_analysis(self, book_id: int, text: str, result: dict) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO analyses (book_id, text, result)"
            " SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM books WHERE id=?)",
            (book_id, text, json.dumps(result, ensure_ascii=False), book_id),
        )

    def delete_book(self, book_id: int) -> None:
        self._db.execute("DELETE FROM books WHERE id=?", (book_id,))

    def close(self) -> None:
        self._db.close()
