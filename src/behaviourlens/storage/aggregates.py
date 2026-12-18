"""Monthly aggregate rows: the exact volume behind each sampled month.

Path: data/aggregates/source=<s>/brand=<b>/<run_id>_<n>.parquet
One row per (source, brand, stratum, month) finalised in a run. If a month is ever finalised
twice (e.g. after its done-marker was cleared), keep the row with the latest finalised_at.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from behaviourlens.utils.timeline import MonthStats

SCHEMA = {
    "source": pl.Utf8,
    "brand_id": pl.Utf8,
    "stratum": pl.Utf8,  # Play: review language; Reddit: subreddit
    "month": pl.Utf8,
    "n_seen": pl.Int64,
    "n_kept": pl.Int64,
    "n_empty_text": pl.Int64,
    "n_developer_replies": pl.Int64,
    "stars_1": pl.Int64,
    "stars_2": pl.Int64,
    "stars_3": pl.Int64,
    "stars_4": pl.Int64,
    "stars_5": pl.Int64,
    "mean_rating": pl.Float64,
    "run_id": pl.Utf8,
    "finalised_at": pl.Datetime("us", "UTC"),
}


@dataclass
class MonthRow:
    stratum: str
    month: str
    stats: MonthStats
    n_kept: int


def write_aggregates(agg_dir: Path, source: str, brand_id: str, run_id: str,
                     rows: list[MonthRow]) -> Path | None:
    if not rows:
        return None
    now = datetime.now(UTC)
    records = [{
        "source": source, "brand_id": brand_id, "stratum": r.stratum, "month": r.month,
        "n_seen": r.stats.n_seen, "n_kept": r.n_kept, "n_empty_text": r.stats.n_empty_text,
        "n_developer_replies": r.stats.n_developer_replies,
        **{f"stars_{k}": r.stats.stars[k] for k in range(1, 6)},
        "mean_rating": r.stats.mean_rating(), "run_id": run_id, "finalised_at": now,
    } for r in rows]
    part = agg_dir / f"source={source}" / f"brand={brand_id}"
    part.mkdir(parents=True, exist_ok=True)
    n = len(list(part.glob(f"{run_id}_*.parquet")))
    final = part / f"{run_id}_{n:04d}.parquet"
    tmp = final.with_suffix(".parquet.tmp")
    pl.DataFrame(records, schema=SCHEMA).write_parquet(tmp, compression="zstd")
    os.replace(tmp, final)
    return final
