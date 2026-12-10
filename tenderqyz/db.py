"""Хранилище на SQLite: профили, лоты, прогресс обучения, знакомства."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    profile     TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lots (
    lot_id        TEXT PRIMARY KEY,          -- "<площадка>:<id>"
    platform      TEXT NOT NULL,             -- goszakup | samruk | demo
    number        TEXT,
    title         TEXT NOT NULL,
    description   TEXT,
    customer      TEXT,
    region        TEXT,
    amount        REAL,
    method        TEXT,
    ktru          TEXT,
    deadline      TEXT,                      -- ISO 8601
    url           TEXT,
    raw           TEXT,
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lots_deadline ON lots(deadline);
CREATE TABLE IF NOT EXISTS sent_lots (
    user_id INTEGER NOT NULL,
    lot_id  TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (user_id, lot_id)
);
CREATE TABLE IF NOT EXISTS progress (
    user_id INTEGER NOT NULL,
    step    INTEGER NOT NULL,
    done_at TEXT NOT NULL,
    PRIMARY KEY (user_id, step)
);
CREATE TABLE IF NOT EXISTS intros (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    from_user   INTEGER NOT NULL,
    to_user     INTEGER NOT NULL,
    message     TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | accepted | declined
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    user_id  INTEGER PRIMARY KEY,
    messages TEXT NOT NULL DEFAULT '[]'
);
"""

LOT_FIELDS = (
    "lot_id", "platform", "number", "title", "description", "customer", "region",
    "amount", "method", "ktru", "deadline", "url", "raw",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.conn:
            yield self.conn

    # --- профили ---
    def get_profile(self, user_id: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT profile FROM users WHERE user_id=?", (user_id,)).fetchone()
        return json.loads(row["profile"]) if row else {}

    def save_profile(self, user_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        profile = self.get_profile(user_id)
        profile.update({k: v for k, v in fields.items() if v is not None})
        ts = now_iso()
        with self.tx() as c:
            c.execute(
                "INSERT INTO users(user_id, profile, created_at, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET profile=excluded.profile, updated_at=excluded.updated_at",
                (user_id, json.dumps(profile, ensure_ascii=False), ts, ts),
            )
        return profile

    def all_users(self) -> list[tuple[int, dict[str, Any]]]:
        rows = self.conn.execute("SELECT user_id, profile FROM users").fetchall()
        return [(r["user_id"], json.loads(r["profile"])) for r in rows]

    # --- лоты ---
    def upsert_lots(self, lots: list[dict[str, Any]]) -> int:
        ts = now_iso()
        new = 0
        with self.tx() as c:
            for lot in lots:
                exists = c.execute("SELECT 1 FROM lots WHERE lot_id=?", (lot["lot_id"],)).fetchone()
                values = [lot.get(f) for f in LOT_FIELDS]
                values[-1] = json.dumps(lot.get("raw") or {}, ensure_ascii=False)
                c.execute(
                    f"INSERT OR REPLACE INTO lots({','.join(LOT_FIELDS)}, fetched_at) "
                    f"VALUES({','.join('?' * len(LOT_FIELDS))}, ?)",
                    (*values, ts),
                )
                new += 0 if exists else 1
        return new

    def get_lot(self, lot_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM lots WHERE lot_id=?", (lot_id,)).fetchone()
        return self._lot(row) if row else None

    def open_lots(self, now: str | None = None) -> list[dict[str, Any]]:
        now = now or now_iso()
        rows = self.conn.execute(
            "SELECT * FROM lots WHERE deadline IS NULL OR deadline >= ? ORDER BY deadline", (now,)
        ).fetchall()
        return [self._lot(r) for r in rows]

    @staticmethod
    def _lot(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d.pop("raw", None)
        return d

    def mark_sent(self, user_id: int, lot_ids: list[str]) -> None:
        ts = now_iso()
        with self.tx() as c:
            c.executemany(
                "INSERT OR IGNORE INTO sent_lots(user_id, lot_id, sent_at) VALUES(?,?,?)",
                [(user_id, lid, ts) for lid in lot_ids],
            )

    def sent_lot_ids(self, user_id: int) -> set[str]:
        rows = self.conn.execute("SELECT lot_id FROM sent_lots WHERE user_id=?", (user_id,)).fetchall()
        return {r["lot_id"] for r in rows}

    # --- обучение ---
    def save_progress(self, user_id: int, step: int) -> list[int]:
        with self.tx() as c:
            c.execute(
                "INSERT OR IGNORE INTO progress(user_id, step, done_at) VALUES(?,?,?)",
                (user_id, step, now_iso()),
            )
        return self.progress(user_id)

    def progress(self, user_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT step FROM progress WHERE user_id=? ORDER BY step", (user_id,)
        ).fetchall()
        return [r["step"] for r in rows]

    # --- знакомства ---
    def create_intro(self, from_user: int, to_user: int, message: str) -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO intros(from_user, to_user, message, created_at) VALUES(?,?,?,?)",
                (from_user, to_user, message, now_iso()),
            )
        return int(cur.lastrowid)

    def get_intro(self, intro_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM intros WHERE id=?", (intro_id,)).fetchone()
        return dict(row) if row else None

    def set_intro_status(self, intro_id: int, status: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE intros SET status=? WHERE id=?", (status, intro_id))

    # --- история диалога ---
    def get_history(self, user_id: int) -> list[dict[str, Any]]:
        row = self.conn.execute("SELECT messages FROM history WHERE user_id=?", (user_id,)).fetchone()
        return json.loads(row["messages"]) if row else []

    def save_history(self, user_id: int, messages: list[dict[str, Any]]) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO history(user_id, messages) VALUES(?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET messages=excluded.messages",
                (user_id, json.dumps(messages, ensure_ascii=False)),
            )

    def reset_history(self, user_id: int) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM history WHERE user_id=?", (user_id,))
