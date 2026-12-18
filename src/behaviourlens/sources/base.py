"""Shared adapter contract.

Two shapes of adapter share this base:

* Streaming (YouTube, Reddit archive API): `fetch()` yields Mentions; `ingest()` batches and writes.
* Sampling (Play Store, Reddit dumps): scan a large stream, keep a bounded sample per month, write
  finalised months plus their aggregate counts. These override `ingest()`.

Cursors (resume tokens, finished months, finished search windows) are staged during a run and
committed only after the data they describe has been written, so a crash never marks unsaved
work as done.
"""

from __future__ import annotations

import json
import logging
import uuid
from abc import ABC
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from behaviourlens.registry import Brand
from behaviourlens.schema import Mention, Source
from behaviourlens.settings import Settings
from behaviourlens.storage import RawWriter, StateStore, WriteResult
from behaviourlens.storage.aggregates import MonthRow, write_aggregates
from behaviourlens.utils.budget import BudgetExceeded

log = logging.getLogger(__name__)

BATCH_SIZE = 500


def new_run_id() -> str:
    return f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"


@dataclass
class IngestResult:
    source: str
    brand_id: str
    received: int = 0
    written: int = 0
    duplicates: int = 0
    files: list[Path] = field(default_factory=list)
    months_finalised: list[str] = field(default_factory=list)
    stopped_reason: str | None = None
    halt: bool = False  # True when a shared quota is spent: later brands must not run
    notes: list[str] = field(default_factory=list)

    def add(self, w: WriteResult) -> None:
        self.received += w.received
        self.written += w.written
        self.duplicates += w.duplicates
        self.files.extend(w.files)


class SourceAdapter(ABC):
    source: Source

    def __init__(self, settings: Settings, state: StateStore, writer: RawWriter, run_id: str):
        self.settings = settings
        self.state = state
        self.writer = writer
        self.run_id = run_id
        self.config = settings.source_config(self.source.value)
        self.ingested_at = datetime.now(UTC)
        self._pending_cursors: dict[tuple[str, str], str] = {}

    @property
    def salt(self) -> str:
        return self.settings.author_hash_salt.get_secret_value()

    def is_configured(self) -> tuple[bool, str]:
        return True, "no credentials needed"

    def fetch(self, brand: Brand, limit: int) -> Iterator[Mention]:
        raise NotImplementedError(f"{type(self).__name__} overrides ingest() instead")

    def default_limit(self) -> int:
        return int(self.config.get("default_limit", 1000))

    # --- cursors ---------------------------------------------------------------------
    def stage_cursor(self, brand_id: str, key: str, value: str) -> None:
        self._pending_cursors[(brand_id, key)] = value

    def _commit_cursors(self, brand_id: str) -> None:
        for (b, key), value in list(self._pending_cursors.items()):
            if b == brand_id:
                self.state.set_cursor(self.source.value, b, key, value)
                del self._pending_cursors[(b, key)]

    def done_months(self, brand_id: str, stratum: str) -> set[str]:
        """Months finalised earlier (committed) or earlier in this run (staged)."""
        key = f"done_months:{stratum}"
        raw = self.state.get_cursor(self.source.value, brand_id, key)
        done = set(json.loads(raw)) if raw else set()
        staged = self._pending_cursors.get((brand_id, key))
        if staged:
            done |= set(json.loads(staged))
        return done

    def stage_done_months(self, brand_id: str, stratum: str, months: set[str]) -> None:
        self.stage_cursor(brand_id, f"done_months:{stratum}", json.dumps(sorted(months)))

    # --- writing ---------------------------------------------------------------------
    def write_months(self, brand: Brand, stratum: str, rows: list[tuple[MonthRow, list[Mention]]],
                     result: IngestResult) -> None:
        """Write sampled mentions and aggregate rows for finalised months, then stage them done."""
        if not rows:
            return
        mentions = [m for _, ms in rows for m in ms]
        for i in range(0, len(mentions), BATCH_SIZE):
            result.add(self.writer.write(mentions[i : i + BATCH_SIZE], self.run_id))
        write_aggregates(self.settings.aggregates_dir, self.source.value, brand.brand_id,
                         self.run_id, [r for r, _ in rows])
        done = self.done_months(brand.brand_id, stratum) | {r.month for r, _ in rows}
        self.stage_done_months(brand.brand_id, stratum, done)
        result.months_finalised.extend(f"{stratum}:{r.month}" for r, _ in rows)

    # --- default streaming ingest ----------------------------------------------------
    def ingest(self, brand: Brand, limit: int | None = None) -> IngestResult:
        limit = limit or self.default_limit()
        result = IngestResult(source=self.source.value, brand_id=brand.brand_id)
        batch: list[Mention] = []
        try:
            for mention in self.fetch(brand, limit):
                batch.append(mention)
                if len(batch) >= BATCH_SIZE:
                    result.add(self.writer.write(batch, self.run_id))
                    batch = []
        except BudgetExceeded as e:
            result.stopped_reason = str(e)
            result.halt = True
            log.warning("stopped early: %s", e)
        finally:
            if batch:
                result.add(self.writer.write(batch, self.run_id))
        self._commit_cursors(brand.brand_id)
        return result
