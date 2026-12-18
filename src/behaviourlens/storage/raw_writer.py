"""Append-only raw (bronze) layer: Parquet partitioned by source / brand / month of creation.

Partitioning by the month an item was *written by its author* (not when we fetched it) makes
timeline queries read only the months they need.

Delivery is at-least-once: a file is written first, then its ids are marked seen. If the process
dies between the two, a re-run can write the same rows again, so the cleaned (silver) layer must
deduplicate on `mention_id`. Within one run and across completed runs, duplicates are skipped here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from behaviourlens.schema import POLARS_SCHEMA, Mention
from behaviourlens.storage.state import StateStore
from behaviourlens.utils.timeline import month_of


@dataclass
class WriteResult:
    received: int = 0
    written: int = 0
    duplicates: int = 0
    files: list[Path] = field(default_factory=list)

    def __iadd__(self, other: WriteResult) -> WriteResult:
        self.received += other.received
        self.written += other.written
        self.duplicates += other.duplicates
        self.files.extend(other.files)
        return self


class RawWriter:
    def __init__(self, raw_dir: Path, state: StateStore):
        self.raw_dir = raw_dir
        self.state = state

    def write(self, mentions: list[Mention], run_id: str) -> WriteResult:
        result = WriteResult(received=len(mentions))
        if not mentions:
            return result

        unique: dict[str, Mention] = {}
        for m in mentions:
            unique.setdefault(m.mention_id, m)

        by_source: dict[str, list[Mention]] = {}
        for m in unique.values():
            by_source.setdefault(m.source.value, []).append(m)

        fresh: list[Mention] = []
        for source, items in by_source.items():
            already = self.state.seen(source, (m.mention_id for m in items))
            fresh.extend(m for m in items if m.mention_id not in already)
        result.duplicates = len(mentions) - len(fresh)
        if not fresh:
            return result

        groups: dict[tuple[str, str, str], list[Mention]] = {}
        for m in fresh:
            key = (m.source.value, m.brand_id, month_of(m.created_at))
            groups.setdefault(key, []).append(m)

        for (source, brand_id, month), items in groups.items():
            part = self.raw_dir / f"source={source}" / f"brand={brand_id}" / f"month={month}"
            part.mkdir(parents=True, exist_ok=True)
            n = len(list(part.glob(f"{run_id}_*.parquet")))
            final = part / f"{run_id}_{n:04d}.parquet"
            tmp = final.with_suffix(".parquet.tmp")
            df = pl.DataFrame([m.to_row() for m in items], schema=POLARS_SCHEMA)
            df.write_parquet(tmp, compression="zstd")
            os.replace(tmp, final)  # atomic: readers never see a half-written file
            self.state.mark_seen(source, (m.mention_id for m in items))
            result.files.append(final)
            result.written += len(items)
        return result
