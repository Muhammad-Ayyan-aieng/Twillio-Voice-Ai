"""SQLite storage for calls and debriefs.

Privacy by design: full phone numbers are never written. We keep a keyed hash (for the
per-number daily limit) and the last four digits (for display and debrief lookup). Debriefs
are reached via an unguessable token, because the page shows the transcript. Without SMS,
the caller hears a 6-digit debrief code at the end of the call; code plus last four digits
of their number lead to the token (see D-017).

Writes happen once at the end of a call, off the real-time path (callers use asyncio.to_thread).
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    call_sid      TEXT PRIMARY KEY,
    scenario_id   TEXT NOT NULL,
    number_hash   TEXT NOT NULL,
    number_last4  TEXT NOT NULL,
    started_at    REAL NOT NULL,
    record_json   TEXT,
    debrief_code  TEXT
);
CREATE INDEX IF NOT EXISTS idx_calls_number ON calls(number_hash, started_at);
CREATE TABLE IF NOT EXISTS debriefs (
    token         TEXT PRIMARY KEY,
    call_sid      TEXT NOT NULL REFERENCES calls(call_sid),
    created_at    REAL NOT NULL,
    score         INTEGER NOT NULL,
    debrief_json  TEXT NOT NULL
);
"""

CODE_DIGITS = 6


class Storage:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            # Databases created before D-017 have no debrief_code column.
            columns = {r["name"] for r in self._conn.execute("PRAGMA table_info(calls)")}
            if "debrief_code" not in columns:
                self._conn.execute("ALTER TABLE calls ADD COLUMN debrief_code TEXT")
            self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_calls_code ON calls(debrief_code)")
            self._conn.commit()

    def register_call(self, call_sid: str, scenario_id: str, number_hash: str, last4: str) -> str:
        """Record a new call and return its debrief code. A repeated CallSid keeps its first code."""
        with self._lock:
            row = self._conn.execute("SELECT debrief_code FROM calls WHERE call_sid = ?", (call_sid,)).fetchone()
            if row is not None and row["debrief_code"]:
                return str(row["debrief_code"])
            code = self._new_code()
            if row is None:
                self._conn.execute(
                    "INSERT INTO calls (call_sid, scenario_id, number_hash, number_last4, started_at, debrief_code) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (call_sid, scenario_id, number_hash, last4, time.time(), code),
                )
            else:
                self._conn.execute("UPDATE calls SET debrief_code = ? WHERE call_sid = ?", (code, call_sid))
            self._conn.commit()
            return code

    def _new_code(self) -> str:
        """A random code not used by any stored call. Caller holds the lock."""
        while True:
            code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
            if self._conn.execute("SELECT 1 FROM calls WHERE debrief_code = ?", (code,)).fetchone() is None:
                return code

    def debrief_code(self, call_sid: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT debrief_code FROM calls WHERE call_sid = ?", (call_sid,)).fetchone()
        return str(row["debrief_code"]) if row is not None and row["debrief_code"] else None

    def find_debrief(self, code: str, last4: str) -> tuple[bool, str | None]:
        """Look up a debrief by code and last four digits.

        Returns (False, None) if no call matches, (True, None) if the call exists but its
        debrief is not ready yet, and (True, token) when it is ready.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT d.token FROM calls c LEFT JOIN debriefs d ON d.call_sid = c.call_sid "
                "WHERE c.debrief_code = ? AND c.number_last4 = ?",
                (code, last4),
            ).fetchone()
        if row is None:
            return False, None
        return True, row["token"]

    def calls_since(self, number_hash: str, since: float) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM calls WHERE number_hash = ? AND started_at >= ?", (number_hash, since)
            ).fetchone()
        return int(row[0])

    def save_record(self, call_sid: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE calls SET record_json = ? WHERE call_sid = ?", (json.dumps(record), call_sid)
            )
            self._conn.commit()

    def save_debrief(self, token: str, call_sid: str, score: int, debrief: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO debriefs (token, call_sid, created_at, score, debrief_json) VALUES (?, ?, ?, ?, ?)",
                (token, call_sid, time.time(), score, json.dumps(debrief)),
            )
            self._conn.commit()

    def get_debrief(self, token: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT d.debrief_json, c.record_json, c.number_last4 FROM debriefs d "
                "JOIN calls c ON c.call_sid = d.call_sid WHERE d.token = ?",
                (token,),
            ).fetchone()
        if row is None:
            return None
        return {
            "debrief": json.loads(row["debrief_json"]),
            "record": json.loads(row["record_json"]) if row["record_json"] else None,
            "number_last4": row["number_last4"],
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
