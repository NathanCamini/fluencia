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
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    """Usado somente pela thread principal."""

    def __init__(self, path: Path):
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        # Sobras de um encerramento abrupto antes da primeira fala
        self._db.execute("DELETE FROM sessions WHERE id NOT IN (SELECT session_id FROM utterances)")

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

    def close(self) -> None:
        self._db.close()
