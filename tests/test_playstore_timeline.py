"""Play Store timeline scanner against a fake, paginated review stream (no network)."""

import json
from datetime import UTC, datetime, timedelta

import google_play_scraper
import polars as pl
import pytest
from google_play_scraper.features.reviews import _ContinuationToken

from behaviourlens.registry import Registry
from behaviourlens.settings import PROJECT_ROOT
from behaviourlens.sources.base import new_run_id
from behaviourlens.sources.playstore import PlayStoreAdapter, map_review
from behaviourlens.utils.timeline import current_month, month_of, next_month

REG = Registry.load(PROJECT_ROOT / "config" / "brands.yaml")
# Zepto without its brands.yaml overrides, so each test's config start_month/max_pages apply.
ZEPTO = REG.get("zepto").model_copy(
    update={"playstore_start_month": None, "playstore_max_pages": None})


def read_all(root) -> pl.DataFrame:
    """Read every Parquet file under root. Walks the tree in Python instead of passing a
    `**` glob to Polars, which is unreliable with Windows backslash paths."""
    files = sorted(root.rglob("*.parquet"))
    assert files, f"no parquet files under {root}"
    return pl.concat([pl.read_parquet(f) for f in files], how="vertical")


def months_ago(n: int) -> datetime:
    d = datetime.now(UTC).replace(day=15, hour=12, minute=0, second=0, microsecond=0)
    for _ in range(n):
        d = (d.replace(day=1) - timedelta(days=1)).replace(day=15)
    return d


def make_stream(per_month: dict[int, int]) -> list[dict]:
    """per_month: {months_ago: n_reviews}. Returns newest-first reviews."""
    out = []
    for ago, n in sorted(per_month.items()):
        base = months_ago(ago)
        for i in range(n):
            out.append({
                "reviewId": f"r{ago}_{i}", "userName": "u", "userImage": "x",
                "content": f"review {ago}/{i}" if i % 10 else "",  # every 10th has no text
                "score": (i % 5) + 1, "thumbsUpCount": 0, "replyContent": None,
                "reviewCreatedVersion": "1.0",
                "at": base - timedelta(minutes=i),
            })
    return sorted(out, key=lambda r: r["at"], reverse=True)


class FakePlay:
    def __init__(self, stream):
        self.stream = stream
        self.calls = 0

    def __call__(self, pkg, lang, country, sort, count, continuation_token=None):
        self.calls += 1
        if continuation_token is not None:
            offset, count = int(continuation_token.token), continuation_token.count
        else:
            offset = 0
        page = self.stream[offset: offset + count]
        nxt = offset + count
        token = str(nxt) if nxt < len(self.stream) else None
        return page, _ContinuationToken(token, lang, country, 2, count, None, None)


@pytest.fixture
def adapter_factory(settings, state, writer, monkeypatch):
    def make(stream, **cfg):
        fake = FakePlay(stream)
        monkeypatch.setattr(google_play_scraper, "reviews", fake)
        a = PlayStoreAdapter(settings, state, writer, new_run_id())
        a.config = {**a.config, "langs": ["en"], "sleep_seconds": 0, "page_size": 50,
                    "per_month_sample": 20, "start_month": month_of(months_ago(6)), **cfg}
        return a, fake
    return make


def _raw(settings):
    return read_all(settings.raw_dir)


def _agg(settings):
    return read_all(settings.aggregates_dir)


def test_forward_finalises_past_months_samples_and_counts(adapter_factory, settings):
    stream = make_stream({0: 30, 1: 200, 2: 15, 3: 100})
    a, _ = adapter_factory(stream, max_pages=100)
    r = a.ingest(ZEPTO)
    # current month never finalised; months 1..3 complete; listing exhausted so 3 is complete too
    finals = {month_of(months_ago(n)) for n in (1, 2, 3)}
    assert {x.split(":")[1] for x in r.months_finalised} == finals
    raw = _raw(settings)
    by_month = raw.group_by(raw["created_at"].dt.strftime("%Y-%m")).len()
    counts = dict(by_month.iter_rows())
    assert counts[month_of(months_ago(1))] == 20                 # capped sample
    assert counts[month_of(months_ago(2))] == 13                 # 15 minus 2 empty texts
    assert current_month() not in counts
    w = raw.filter(raw["created_at"].dt.strftime("%Y-%m") == month_of(months_ago(1)))
    assert w["sample_weight"].unique().to_list() == [pytest.approx(180 / 20)]
    agg = _agg(settings).filter(pl.col("month") == month_of(months_ago(1))).row(0, named=True)
    assert agg["n_seen"] == 200 and agg["n_kept"] == 20 and agg["n_empty_text"] == 20
    assert sum(agg[f"stars_{k}"] for k in range(1, 6)) == 200
    assert "userName" not in json.loads(raw["raw_json"][0])


def test_zero_months_get_zero_rows(adapter_factory, settings):
    stream = make_stream({1: 5, 3: 5})  # nothing two months ago
    a, _ = adapter_factory(stream)
    a.ingest(ZEPTO)
    agg = _agg(settings)
    gap = agg.filter(pl.col("month") == month_of(months_ago(2))).row(0, named=True)
    assert gap["n_seen"] == 0 and gap["n_kept"] == 0


def test_budget_discards_partial_month_then_backfill_resumes(adapter_factory, settings, state):
    stream = make_stream({1: 100, 2: 100, 3: 100, 4: 100})
    a, _ = adapter_factory(stream, max_pages=5)            # 250 reviews: months 1,2 + half of 3
    r = a.ingest(ZEPTO)
    m1, m2, m3, m4 = (month_of(months_ago(n)) for n in (1, 2, 3, 4))
    assert sorted(x.split(":")[1] for x in r.months_finalised) == [m2, m1]
    assert "budget" in r.stopped_reason
    saved = json.loads(state.get_cursor("playstore", "zepto", "backfill_cursor:en"))
    assert saved["month"] == m3

    b, fake = adapter_factory(stream, max_pages=50)
    r2 = b.ingest(ZEPTO, mode="backfill")
    assert sorted(x.split(":")[1] for x in r2.months_finalised) == [m4, m3]
    assert fake.calls < 6                                   # resumed mid-stream, not from the top
    assert state.get_cursor("playstore", "zepto", "backfill_cursor:en") == ""
    agg = _agg(settings)
    assert agg.filter(pl.col("month") == m3)["n_seen"].to_list() == [100]  # counted once, fully


def test_forward_stops_at_first_done_month(adapter_factory, settings):
    stream = make_stream({1: 60, 2: 60})
    a, _ = adapter_factory(stream)
    a.ingest(ZEPTO)
    newer = make_stream({0: 10, 1: 60, 2: 60})
    b, fake = adapter_factory(newer)
    r = b.ingest(ZEPTO)
    assert r.months_finalised == []          # only the current month is new: not finalised
    assert fake.calls == 1                   # hit a done month on the first page and stopped


def test_months_before_start_are_ignored(adapter_factory, settings):
    stream = make_stream({1: 10, 8: 10})
    a, _ = adapter_factory(stream, start_month=month_of(months_ago(3)))
    r = a.ingest(ZEPTO)
    assert {x.split(":")[1] for x in r.months_finalised} == {
        month_of(months_ago(1))}  # month 8 is before start; scan ended at start so 1 is complete


def test_map_review_handles_naive_local_time():
    naive = datetime(2026, 1, 1, 12, 0)
    m = map_review({"reviewId": "a", "content": "ok", "score": 5, "at": naive},
                   brand_id="zepto", package="p", lang="en", run_id="r",
                   ingested_at=datetime.now(UTC), salt="s", sample_weight=3.0)
    assert m.created_at == naive.astimezone().astimezone(UTC)
    assert m.sample_weight == 3.0
    assert next_month("2026-01") == "2026-02"


def test_brand_page_budget_overrides_config_and_cli_overrides_brand(adapter_factory):
    stream = make_stream({1: 100, 2: 100, 3: 100})           # 6 pages of 50
    brand = ZEPTO.model_copy(update={"playstore_max_pages": 1})
    a, fake = adapter_factory(stream, max_pages=100)
    a.ingest(brand)
    assert fake.calls == 1                                  # brand's budget, not config's 100
    b, fake2 = adapter_factory(stream, max_pages=100)
    b.ingest(brand, mode="backfill", max_pages=2)
    assert fake2.calls == 2                                 # CLI --max-pages beats the brand


def test_brand_start_month_overrides_config(adapter_factory):
    stream = make_stream({1: 10, 3: 10, 8: 10})
    a, _ = adapter_factory(stream, start_month=month_of(months_ago(12)))
    r = a.ingest(ZEPTO.model_copy(update={"playstore_start_month": month_of(months_ago(4))}))
    months = {x.split(":")[1] for x in r.months_finalised}
    assert month_of(months_ago(8)) not in months            # before the brand's start month
    assert {month_of(months_ago(n)) for n in (1, 2, 3)} <= months


def test_registry_start_months_are_valid():
    from pydantic import ValidationError

    for b in REG.select():
        assert b.playstore_start_month, f"{b.brand_id} has no Play Store start month"
    with pytest.raises(ValidationError):
        ZEPTO.model_validate({**ZEPTO.model_dump(), "playstore_start_month": "2025-13"})


def test_coverage_export(adapter_factory, settings, tmp_path):
    from behaviourlens.storage.coverage import export, load_monthly, summarise

    a, _ = adapter_factory(make_stream({1: 30, 2: 0, 3: 20}))
    a.ingest(ZEPTO)
    monthly = load_monthly(settings.aggregates_dir)
    s = summarise(monthly).row(0, named=True)
    assert (s["source"], s["brand_id"], s["months"], s["gaps"]) == ("playstore", "zepto", 3, [])
    assert s["seen"] == 50
    md, csv = export(settings.aggregates_dir, REG.select(), tmp_path / "docs" / "coverage.md")
    text = md.read_text(encoding="utf-8")
    assert "## playstore" in text and "| zepto | quick_commerce |" in text
    assert "No data yet:" in text and "zomato" in text
    assert pl.read_csv(csv).height == 3


def test_ctrl_c_saves_finished_months_and_resume_point(adapter_factory, settings, state,
                                                       monkeypatch):
    stream = make_stream({1: 100, 2: 100, 3: 100, 4: 100})
    a, fake = adapter_factory(stream, max_pages=100)
    real = fake.__call__

    def stop_on_6th(*args, **kwargs):
        if fake.calls == 5:
            raise KeyboardInterrupt
        return real(*args, **kwargs)

    monkeypatch.setattr(google_play_scraper, "reviews", stop_on_6th)
    r = a.ingest(ZEPTO)
    m1, m2, m3 = (month_of(months_ago(n)) for n in (1, 2, 3))
    assert r.halt and "stopped" in r.stopped_reason
    assert sorted(x.split(":")[1] for x in r.months_finalised) == [m2, m1]  # m3 was partial
    saved = json.loads(state.get_cursor("playstore", "zepto", "backfill_cursor:en"))
    assert saved["month"] == m3
    assert len(read_all(settings.raw_dir)) == 2 * 20
