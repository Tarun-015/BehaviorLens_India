"""Ingestion state in SQLite: seen ids (dedup), incremental cursors and an API spend ledger."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_ids (
    source TEXT NOT NULL,
    mention_id TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    PRIMARY KEY (source, mention_id)
);
CREATE TABLE IF NOT EXISTS cursors (
    source TEXT NOT NULL,
    brand_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source, brand_id, key)
);
CREATE TABLE IF NOT EXISTS spend_ledger (
    ts TEXT NOT NULL,
    source TEXT NOT NULL,
    run_id TEXT NOT NULL,
    units INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_spend_source_ts ON spend_ledger (source, ts);
"""

_CHUNK = 500


def _now() -> str:
    return datetime.now(UTC).isoformat()


class StateStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # timeout: two `bl` commands (e.g. Play Store and Reddit) may run at the same time
        self._conn = sqlite3.connect(path, timeout=60)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # --- dedup -------------------------------------------------------------------------
    def seen(self, source: str, mention_ids: Iterable[str]) -> set[str]:
        ids = list(mention_ids)
        found: set[str] = set()
        for i in range(0, len(ids), _CHUNK):
            chunk = ids[i : i + _CHUNK]
            marks = ",".join("?" * len(chunk))
            rows = self._conn.execute(
                f"SELECT mention_id FROM seen_ids WHERE source = ? AND mention_id IN ({marks})",
                [source, *chunk],
            )
            found.update(r[0] for r in rows)
        return found

    def mark_seen(self, source: str, mention_ids: Iterable[str]) -> None:
        now = _now()
        self._conn.executemany(
            "INSERT OR IGNORE INTO seen_ids (source, mention_id, first_seen) VALUES (?, ?, ?)",
            [(source, m, now) for m in mention_ids],
        )
        self._conn.commit()

    # --- cursors -----------------------------------------------------------------------
    def get_cursor(self, source: str, brand_id: str, key: str) -> str | None:
        row = self._conn.execute(
            "SELECT value FROM cursors WHERE source = ? AND brand_id = ? AND key = ?",
            (source, brand_id, key),
        ).fetchone()
        return row[0] if row else None

    def set_cursor(self, source: str, brand_id: str, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO cursors (source, brand_id, key, value, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (source, brand_id, key)"
            " DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (source, brand_id, key, value, _now()),
        )
        self._conn.commit()

    # --- spend ledger ------------------------------------------------------------------
    def record_spend(
        self, source: str, run_id: str, units: int, cost_usd: float = 0.0, note: str = ""
    ) -> None:
        self._conn.execute(
            "INSERT INTO spend_ledger (ts, source, run_id, units, cost_usd, note)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), source, run_id, units, cost_usd, note),
        )
        self._conn.commit()

    def spend_since(
        self, source: str, since: datetime, run_id: str | None = None
    ) -> tuple[int, float]:
        sql = (
            "SELECT COALESCE(SUM(units), 0), COALESCE(SUM(cost_usd), 0)"
            " FROM spend_ledger WHERE source = ? AND ts >= ?"
        )
        params: list = [source, since.astimezone(UTC).isoformat()]
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        units, cost = self._conn.execute(sql, params).fetchone()
        return int(units), float(cost)
