"""YouTube windows, Arctic Shift API and dump import, all offline."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import polars as pl
import pytest
import respx
import zstandard
from pydantic import SecretStr

from behaviourlens.registry import Registry
from behaviourlens.settings import PROJECT_ROOT
from behaviourlens.sources import reddit_common
from behaviourlens.sources.base import new_run_id
from behaviourlens.sources.reddit_archive import API as AS_API
from behaviourlens.sources.reddit_archive import RedditArchiveAdapter
from behaviourlens.sources.reddit_dump import RedditDumpImporter
from behaviourlens.sources.youtube import API as YT_API
from behaviourlens.sources.youtube import YouTubeAdapter, map_comment
from behaviourlens.utils.timeline import month_of

REG = Registry.load(PROJECT_ROOT / "config" / "brands.yaml")
NOW = datetime(2026, 12, 18, tzinfo=UTC)


def read_all(root) -> pl.DataFrame:
    """Read every Parquet file under root. Walks the tree in Python instead of passing a
    `**` glob to Polars, which is unreliable with Windows backslash paths."""
    files = sorted(root.rglob("*.parquet"))
    assert files, f"no parquet files under {root}"
    return pl.concat([pl.read_parquet(f) for f in files], how="vertical")


def _thread(cid: str, vid: str, text: str = "zepto fast hai") -> dict:
    return {"snippet": {"videoId": vid, "totalReplyCount": 0, "topLevelComment": {
        "id": cid, "snippet": {"videoId": vid, "textOriginal": text, "likeCount": 1,
                               "publishedAt": "2024-06-01T00:00:00Z",
                               "authorChannelId": {"value": "UCx"}}}}}


# ------------------------------------------------------------------------- YouTube
def test_youtube_comment_mapping_keeps_video_context():
    video = {"id": "v1", "title": "Zepto review", "channelId": "UCcreator",
             "publishedAt": "2023-01-01T00:00:00Z", "window": "2023"}
    m = map_comment(_thread("c1", "v1"), brand_id="zepto", video=video, query="q", run_id="r",
                    ingested_at=NOW, salt="s")
    assert m.title == "Zepto review" and m.parent_id == "v1" and m.url.endswith("lc=c1")
    assert json.loads(m.raw_json)["video"]["channelId"] == "UCcreator"


@respx.mock
def test_youtube_searches_each_year_and_remembers_done_windows(settings, state, writer):
    settings.youtube_api_key = SecretStr("k")
    search = respx.get(f"{YT_API}/search").mock(side_effect=lambda req: httpx.Response(
        200, json={"items": [{"id": {"videoId": f"v{req.url.params['publishedAfter'][:4]}"},
                              "snippet": {"title": "t", "channelId": "c"}}]}))
    respx.get(f"{YT_API}/commentThreads").mock(side_effect=lambda req: httpx.Response(
        200, json={"items": [_thread(f"c_{req.url.params['videoId']}",
                                     req.url.params["videoId"])]}))
    a = YouTubeAdapter(settings, state, writer, new_run_id())
    a.config = {**a.config, "start_year": datetime.now(UTC).year - 2,
                "query_templates": ["{name} review"]}
    r = a.ingest(REG.get("zepto"), limit=100)
    assert search.call_count == 3 and r.written == 3
    years = sorted(c.request.url.params["publishedAfter"][:4] for c in search.calls)
    assert len(set(years)) == 3

    b = YouTubeAdapter(settings, state, writer, new_run_id())
    b.config = a.config
    b.ingest(REG.get("zepto"), limit=100)
    assert search.call_count == 3  # all windows done: no new searches


@respx.mock
def test_youtube_quota_error_halts(settings, state, writer):
    settings.youtube_api_key = SecretStr("k")
    respx.get(f"{YT_API}/search").mock(return_value=httpx.Response(
        403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}}))
    a = YouTubeAdapter(settings, state, writer, new_run_id())
    r = a.ingest(REG.get("zepto"), limit=100)
    assert r.halt and "quotaExceeded" in r.stopped_reason


@respx.mock
def test_youtube_skips_disabled_comments(settings, state, writer):
    settings.youtube_api_key = SecretStr("k")
    respx.get(f"{YT_API}/search").mock(return_value=httpx.Response(200, json={"items": [
        {"id": {"videoId": "v1"}, "snippet": {"title": "a"}},
        {"id": {"videoId": "v2"}, "snippet": {"title": "b"}}]}))
    respx.get(f"{YT_API}/commentThreads", params={"videoId": "v1"}).mock(
        return_value=httpx.Response(403, json={"error": {"errors": [
            {"reason": "commentsDisabled"}]}}))
    respx.get(f"{YT_API}/commentThreads", params={"videoId": "v2"}).mock(
        return_value=httpx.Response(200, json={"items": [_thread("c2", "v2")]}))
    a = YouTubeAdapter(settings, state, writer, new_run_id())
    a.config = {**a.config, "start_year": datetime.now(UTC).year}
    assert a.ingest(REG.get("zepto"), limit=100).written == 1


# ------------------------------------------------------------------- Reddit common
def test_reddit_mapping_post_and_comment():
    post = {"id": "abc", "title": "Zepto vs Blinkit?", "selftext": "[removed]",
            "created_utc": "1700000000", "score": 4, "num_comments": 2, "subreddit": "bangalore",
            "author": "someone"}
    m = reddit_common.map_item(post, brand_id="zepto", query="q", run_id="r",
                               ingested_at=NOW, salt="s")
    assert m.native_id == "t3_abc" and m.text == "Zepto vs Blinkit?"
    assert m.url == "https://www.reddit.com/r/bangalore/comments/abc/"
    assert "author" not in json.loads(m.raw_json)
    c = {"id": "x1", "body": "[deleted]", "created_utc": 1700000100, "link_id": "t3_abc"}
    assert reddit_common.map_item(c, brand_id="zepto", query="q", run_id="r",
                                  ingested_at=NOW, salt="s") is None
    assert not reddit_common.usable({**c, "body": "ok", "author": "AutoModerator"})


# ---------------------------------------------------------------- Arctic Shift API
def _post(pid: str, title: str, ts: int, n_comments: int = 0) -> dict:
    return {"id": pid, "title": title, "selftext": "", "created_utc": ts, "score": 1,
            "num_comments": n_comments, "subreddit": "bangalore",
            "permalink": f"/r/bangalore/comments/{pid}/"}


@respx.mock
def test_arctic_shift_filters_matches_reads_threads_and_marks_windows(settings, state, writer):
    last = month_of(datetime.now(UTC).replace(day=1) - timedelta(days=1))
    ts = int(datetime.fromisoformat(f"{last}-10T00:00:00+00:00").timestamp())
    posts = respx.get(f"{AS_API}/posts/search").mock(side_effect=lambda req: httpx.Response(
        200, json={"data": [_post("p1", "Zepto delivery was 40 mins late", ts, 3),
                            _post("p2", "zeptonow coupon spam", ts + 5)]}
        if req.url.params["query"] == "Zepto" else {"data": []}))
    respx.get(f"{AS_API}/comments/tree").mock(return_value=httpx.Response(200, json={"data": [
        {"kind": "t1", "data": {"id": "c1", "body": "same, refund took a week",
                                "created_utc": ts + 60, "link_id": "t3_p1"}},
        {"kind": "more", "data": {}}]}))
    a = RedditArchiveAdapter(settings, state, writer, new_run_id())
    a.config = {**a.config, "start_month": last, "end_month": last, "max_keywords": 1}
    brand = REG.get("zepto").model_copy(update={"subreddits": ["bangalore"]})
    r = a.ingest(brand, limit=100)
    assert r.written == 2  # p1 + its comment; p2 rejected by word-boundary matching
    df = read_all(settings.raw_dir)
    assert set(df["native_id"]) == {"t3_p1", "t1_c1"}
    assert df.filter(pl.col("native_id") == "t1_c1")["title"][0].startswith("Zepto delivery")
    calls = posts.call_count
    b = RedditArchiveAdapter(settings, state, writer, new_run_id())
    b.config = a.config
    b.ingest(brand, limit=100)
    assert posts.call_count == calls  # window already done


@respx.mock
def test_arctic_shift_refusal_skips_subreddit(settings, state, writer):
    respx.get(f"{AS_API}/posts/search").mock(return_value=httpx.Response(
        400, json={"error": "query not supported for this subreddit"}))
    a = RedditArchiveAdapter(settings, state, writer, new_run_id())
    last = month_of(datetime.now(UTC).replace(day=1) - timedelta(days=1))
    a.config = {**a.config, "start_month": last, "end_month": last}
    brand = REG.get("zepto").model_copy(update={"subreddits": ["india", "bangalore"]})
    r = a.ingest(brand, limit=100)
    assert r.written == 0 and r.stopped_reason is None


# -------------------------------------------------------------------- dump import
def _write_dump(path, objs, compress=True):
    data = "\n".join(json.dumps(o) for o in objs).encode()
    path.write_bytes(zstandard.ZstdCompressor().compress(data) if compress else data)


def _ts(month: str, day: int = 5) -> int:
    return int(datetime.fromisoformat(f"{month}-{day:02d}T00:00:00+00:00").timestamp())


@pytest.mark.parametrize("compress", [True, False])
def test_dump_import_samples_per_month_and_is_idempotent(settings, state, writer, tmp_path,
                                                         compress):
    objs = []
    for i in range(30):  # 2023-01: 30 Zepto comments -> capped
        objs.append({"id": f"a{i}", "body": f"Zepto order {i} late", "created_utc": _ts("2023-01"),
                     "subreddit": "Bangalore", "author": f"u{i}", "link_id": "t3_x"})
    objs.append({"id": "b1", "body": "nothing relevant", "created_utc": _ts("2023-02"),
                 "subreddit": "Bangalore", "author": "u"})
    objs.append({"id": "b2", "body": "Grofers was better", "created_utc": _ts("2023-03"),
                 "subreddit": "Bangalore", "author": "u"})
    objs.append({"id": "b3", "body": "Zepto bot msg", "created_utc": _ts("2023-03"),
                 "subreddit": "Bangalore", "author": "AutoModerator"})
    f = tmp_path / ("bangalore_comments.zst" if compress else "bangalore_comments.jsonl")
    _write_dump(f, objs, compress)

    imp = RedditDumpImporter(settings, state, writer, new_run_id())
    brands = [REG.get("zepto"), REG.get("blinkit")]
    res = imp.import_files(brands, [f])
    assert res["zepto"].written == 30 and res["blinkit"].written == 1

    agg = read_all(settings.aggregates_dir)
    z = {r["month"]: r for r in agg.filter(pl.col("brand_id") == "zepto").iter_rows(named=True)}
    assert set(z) == {"2023-01", "2023-02", "2023-03"}  # file span, zero-filled
    assert z["2023-01"]["n_seen"] == 30 and z["2023-02"]["n_seen"] == 0
    assert z["2023-03"]["n_seen"] == 0  # AutoModerator excluded
    assert z["2023-01"]["stratum"] == "bangalore:comments"

    again = RedditDumpImporter(settings, state, writer, new_run_id()).import_files(brands, [f])
    assert again["zepto"].written == 0 and again["zepto"].months_finalised == []


def test_dump_import_caps_sample(settings, state, writer, tmp_path, monkeypatch):
    objs = [{"id": f"a{i}", "body": "Zepto again", "created_utc": _ts("2023-01"),
             "subreddit": "india", "author": "u"} for i in range(50)]
    f = tmp_path / "india_comments.zst"
    _write_dump(f, objs)
    real = settings.source_config

    def cfg(source):
        c = dict(real(source))
        if source == "reddit_dump":
            c["per_month_sample"] = 10
        return c

    monkeypatch.setattr(type(settings), "source_config", lambda self, s: cfg(s))
    res = RedditDumpImporter(settings, state, writer, new_run_id()).import_files(
        [REG.get("zepto")], [f])
    assert res["zepto"].written == 10
    df = read_all(settings.raw_dir)
    assert df["sample_weight"].unique().to_list() == [5.0]
