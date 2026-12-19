from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from behaviourlens.schema import Mention, Source, make_mention_id
from behaviourlens.utils.budget import Budget, BudgetExceeded


def _m(native: str, now: datetime, brand: str = "zepto") -> Mention:
    return Mention(
        mention_id=make_mention_id(Source.PLAYSTORE, native, brand), source=Source.PLAYSTORE,
        native_id=native, brand_id=brand, text=f"review {native}", created_at=now,
        ingest_run_id="run1", ingested_at=now, raw_json="{}",
    )


def test_writer_partitions_and_dedups(writer, settings, now):
    first = writer.write([_m("a", now), _m("b", now), _m("a", now)], "run1")
    assert (first.written, first.duplicates) == (2, 1)
    path = first.files[0]
    assert path.parent == settings.raw_dir / "source=playstore" / "brand=zepto" / "month=2026-12"
    df = pl.read_parquet(path)
    assert df.height == 2
    assert df.schema["created_at"] == pl.Datetime("us", "UTC")

    second = writer.write([_m("b", now), _m("c", now)], "run2")
    assert (second.written, second.duplicates) == (1, 1)
    assert not list(settings.raw_dir.rglob("*.tmp"))


def test_cursor_roundtrip(state):
    assert state.get_cursor("playstore", "zepto", "k") is None
    state.set_cursor("playstore", "zepto", "k", "100")
    state.set_cursor("playstore", "zepto", "k", "200")
    assert state.get_cursor("playstore", "zepto", "k") == "200"


def _budget(state, limit=150):
    return Budget(state, "youtube", "r1",
                  window_start=lambda: datetime.now(UTC) - timedelta(hours=1), window_limit=limit)


def test_budget_blocks_before_quota_is_exceeded(state):
    b = _budget(state)
    b.check(100)
    b.record(100)
    with pytest.raises(BudgetExceeded):
        b.check(100)
    b.check(50)


def test_budget_counts_spend_across_runs(state):
    _budget(state).record(120)
    with pytest.raises(BudgetExceeded):
        Budget(state, "youtube", "r2", window_start=lambda: datetime.now(UTC) - timedelta(hours=1),
               window_limit=150).check(40)
