"""Import Reddit history from downloaded archive dump files (offline, any size).

Where to get files (see docs/data_sources.md):
  * per-subreddit dumps (e.g. `india_comments.zst`, `india_submissions.zst`), split by u/Watchful1
    from the Pushshift + Arctic Shift archives and shared on Academic Torrents;
  * Arctic Shift's download tool for smaller subreddits (.zst or .jsonl).

One pass reads a file line by line (zstd stream, never fully in memory), keeps items inside
[start_month, end_month] that match any selected brand, and per (brand, stratum, month) keeps
exact counts plus a uniform sample of at most `per_month_sample` items. The stratum is
"<subreddit>:posts" or "<subreddit>:comments", so a subreddit's two files are tracked separately.
Months already imported for that (brand, stratum) are skipped: re-importing a file adds nothing.

Comments are matched on their own text only. A comment saying "same here, refund never came"
under a Zepto post is missed here; the Arctic Shift route reads whole threads instead.
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

from behaviourlens.registry import Brand
from behaviourlens.schema import Mention, Source
from behaviourlens.sources.base import IngestResult, SourceAdapter
from behaviourlens.sources.reddit_common import (
    comment_text,
    created,
    is_post,
    map_item,
    post_text,
    trim,
    usable,
)
from behaviourlens.storage.aggregates import MonthRow
from behaviourlens.utils.matching import BrandMatcher
from behaviourlens.utils.timeline import (
    MonthStats,
    Reservoir,
    current_month,
    month_of,
    months_between,
)

log = logging.getLogger(__name__)

PROGRESS_EVERY = 1_000_000


def iter_dump(path: Path) -> Iterator[dict]:
    """Yield JSON objects from .zst (zstd NDJSON) or plain .jsonl/.ndjson files."""
    if path.suffix == ".zst":
        import zstandard

        with path.open("rb") as fh:
            dctx = zstandard.ZstdDecompressor(max_window_size=2**31)
            with dctx.stream_reader(fh) as reader:
                text = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
                yield from _parse_lines(text, path)
    else:
        with path.open(encoding="utf-8", errors="replace") as text:
            yield from _parse_lines(text, path)


def _parse_lines(lines, path: Path) -> Iterator[dict]:
    bad = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            bad += 1
    if bad:
        log.warning("%s: skipped %d malformed lines", path.name, bad)


class RedditDumpImporter(SourceAdapter):
    source = Source.REDDIT

    def import_files(self, brands: list[Brand], paths: list[Path]) -> dict[str, IngestResult]:
        results = {b.brand_id: IngestResult(source=self.source.value, brand_id=b.brand_id)
                   for b in brands}
        for path in paths:
            self._import_file(brands, path, results)
        for b in brands:
            self._commit_cursors(b.brand_id)
        return results

    def _import_file(self, brands: list[Brand], path: Path,
                     results: dict[str, IngestResult]) -> None:
        cfg = self.settings.source_config("reddit_dump")
        start = str(cfg.get("start_month", "2018-01"))
        end = cfg.get("end_month") or current_month()
        k = int(cfg.get("per_month_sample", 400))
        seed = str(cfg.get("seed", "behaviourlens"))
        by_id = {b.brand_id: b for b in brands}
        matcher = BrandMatcher(brands)
        now_m = current_month()

        stats: dict[tuple[str, str, str], MonthStats] = {}
        samples: dict[tuple[str, str, str], Reservoir] = {}
        done_cache: dict[tuple[str, str], set[str]] = {}
        file_months: dict[str, list[str]] = {}  # stratum -> [min, max] month in file
        lines = matched = 0

        for obj in iter_dump(path):
            lines += 1
            if lines % PROGRESS_EVERY == 0:
                log.info("%s: %d lines read, %d brand matches", path.name, lines, matched)
            if "created_utc" not in obj or "id" not in obj:
                continue
            m = month_of(created(obj))
            kind = "posts" if is_post(obj) else "comments"
            sub = f"{(obj.get('subreddit') or 'unknown').lower()}:{kind}"
            span = file_months.setdefault(sub, [m, m])
            span[0], span[1] = min(span[0], m), max(span[1], m)
            if m < start or m > end or m == now_m or not usable(obj):
                continue
            text = post_text(obj) if is_post(obj) else comment_text(obj)
            for brand_id in matcher.match(text):
                done = done_cache.setdefault(
                    (brand_id, sub), self.done_months(brand_id, sub))
                if m in done:
                    continue
                key = (brand_id, sub, m)
                if key not in stats:
                    stats[key] = MonthStats()
                    samples[key] = Reservoir(k, seed, brand_id, sub, m)
                stats[key].observe(text=text)
                samples[key].offer(trim(obj))
                matched += 1

        log.info("%s: done, %d lines, %d brand matches", path.name, lines, matched)
        query = f"dump:{path.name}"
        for brand_id, brand in by_id.items():
            for sub, (lo, hi) in file_months.items():
                done = done_cache.get((brand_id, sub)) or self.done_months(brand_id, sub)
                rows: list[tuple[MonthRow, list[Mention]]] = []
                for m in months_between(max(lo, start), min(hi, end)):
                    if m == now_m or m in done:
                        continue
                    st = stats.get((brand_id, sub, m), MonthStats())
                    res = samples.get((brand_id, sub, m))
                    kept = res.items if res else []
                    weight = res.weight if res else None
                    mentions = [mm for o in kept if (mm := map_item(
                        o, brand_id=brand_id, query=query, run_id=self.run_id,
                        ingested_at=self.ingested_at, salt=self.salt, sample_weight=weight))]
                    rows.append((MonthRow(stratum=sub, month=m, stats=st,
                                          n_kept=len(mentions)), mentions))
                self.write_months(brand, sub, rows, results[brand_id])
            results[brand_id].notes.append(f"{path.name}: {lines} lines read")
