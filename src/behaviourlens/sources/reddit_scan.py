"""Historical Reddit via the Arctic Shift API, scanning whole subreddits (no keyword search).

Arctic Shift refuses keyword search (HTTP 422) on very active subreddits such as r/india or
r/bangalore. Plain listing by subreddit and time still works, so this route reads every post of a
subreddit month by month (`limit=auto`: 100-1,000 posts per request) and matches all brands
locally in one pass, with the same word-boundary rules and exclusions as everywhere else.

Per (brand, "<subreddit>:posts", month): exact count of matching posts + a uniform sample of at
most `posts_per_month_sample` (Reservoir), written with zero rows for brands with no match.
For up to `threads_per_brand_month` sampled posts with comments (most-commented first), the
comment thread is read and stored too (comments are context, not counted in the aggregates).

A month is finalised for all selected brands at once and committed immediately, so stopping the
run (Ctrl+C or closing the window) loses at most the month in progress.

Arctic Shift answers some requests with HTTP 422 when a query times out under load (the same
subreddit-month often works a minute later). Such requests are retried with growing pauses and a
smaller page size; a month that still fails is skipped (left undone for the next run), and a
subreddit is abandoned for this run only after `max_consecutive_failures` months fail in a row.
"""

from __future__ import annotations

import json
import logging
import time

import httpx

from behaviourlens.registry import Brand
from behaviourlens.schema import Mention, Source
from behaviourlens.sources.base import IngestResult, SourceAdapter
from behaviourlens.sources.reddit_common import (
    is_post,
    iter_comments,
    map_item,
    post_text,
    trim,
    usable,
)
from behaviourlens.storage.aggregates import MonthRow
from behaviourlens.utils.http import RateLimiter, RetryableHTTPError, build_client, request_json
from behaviourlens.utils.matching import BrandMatcher
from behaviourlens.utils.timeline import (
    MonthStats,
    Reservoir,
    current_month,
    month_start,
    months_between,
    next_month,
)

log = logging.getLogger(__name__)

RETRY_STATUS = {408, 422, 502, 503, 504}
RETRY_WAITS = (10, 30, 90)  # seconds before each retry
NETWORK_WAITS = (30, 60, 120, 300, 600, 900)  # internet down (DNS, Wi-Fi, sleep): ~34 min total

API = "https://arctic-shift.photon-reddit.com/api"
SCAN_ID = "_subreddit_scan"  # pseudo brand id holding per-subreddit progress


class RedditScanAdapter(SourceAdapter):
    source = Source.REDDIT

    def scan(self, brands: list[Brand], subreddits: list[str],
             stop_after_months: int | None = None) -> dict[str, IngestResult]:
        cfg = self.config
        start = str(cfg.get("start_month", "2020-01"))
        end = cfg.get("end_month") or current_month()
        results = {b.brand_id: IngestResult(source=self.source.value, brand_id=b.brand_id)
                   for b in brands}
        matcher = BrandMatcher(brands)
        limiter = RateLimiter(float(cfg.get("min_interval_seconds", 1.5)))
        headers = {"User-Agent": self.settings.http_user_agent}
        done_count = 0
        max_fail = int(cfg.get("max_consecutive_failures", 3))

        with build_client(headers=headers, timeout_s=120) as client:
            for sub in subreddits:
                sub = sub.lower().removeprefix("r/")
                key = f"done_months:{sub}:scan"
                raw = self.state.get_cursor(self.source.value, SCAN_ID, key)
                done = set(json.loads(raw)) if raw else set()
                failures = 0
                for month in months_between(start, end):
                    if month == current_month() or month in done:
                        continue
                    try:
                        n_posts = self._scan_month(client, limiter, sub, month, brands,
                                                   matcher, results)
                    except (httpx.HTTPStatusError, RetryableHTTPError, httpx.TransportError) as e:
                        failures += 1
                        log.warning("r/%s %s: failed after retries (%s); left for the next run",
                                    sub, month, _short(e))
                        if failures >= max_fail:
                            msg = (f"r/{sub} stopped at {month} after {failures} failed months "
                                   "in a row; re-run later")
                            log.warning(msg)
                            for r in results.values():
                                r.notes.append(msg)
                            break
                        continue
                    failures = 0
                    done.add(month)
                    self.stage_cursor(SCAN_ID, key, json.dumps(sorted(done)))
                    for b in brands:
                        self._commit_cursors(b.brand_id)
                    self._commit_cursors(SCAN_ID)
                    log.info("r/%s %s: %s posts scanned", sub, month, f"{n_posts:,}")
                    done_count += 1
                    if stop_after_months and done_count >= stop_after_months:
                        return results
        return results

    # ---------------------------------------------------------------------------------
    def _posts(self, client, limiter, sub: str, month: str):
        """Yield every post of r/sub created in `month`, oldest first."""
        after = int(month_start(month).timestamp())
        before = int(month_start(next_month(month)).timestamp())
        seen: set[str] = set()
        limit = self.config.get("scan_page_limit", "auto")
        while True:
            res, limit = self._get_posts(client, limiter, {
                "subreddit": sub, "after": after, "before": before, "sort": "asc",
                "limit": limit,
            })
            batch = res.get("data") or []
            fresh = [p for p in batch if p.get("id") not in seen]
            for p in fresh:
                seen.add(p["id"])
                yield p
            if len(batch) < 100 or not fresh:
                return
            last = int(float(batch[-1]["created_utc"]))
            after = last if last > after else after + 1

    def _get_posts(self, client, limiter, params):
        """GET posts/search, retrying load-related failures with a smaller page size.

        Returns (json, limit) so the caller keeps the smaller page size once it was needed."""
        last: Exception | None = None
        for wait in (0, *RETRY_WAITS):
            if wait:
                log.info("r/%s: Arctic Shift busy (%s); retrying in %ss with limit=100",
                         params["subreddit"], _short(last), wait)
                time.sleep(wait)
                params = {**params, "limit": 100}
            try:
                return (request_json(client, "GET", f"{API}/posts/search", limiter=limiter,
                                     params=params), params["limit"])
            except httpx.HTTPStatusError as e:
                if e.response.status_code not in RETRY_STATUS:
                    raise
                last = e
            except RetryableHTTPError as e:
                last = e
            except httpx.TransportError as e:  # no connection at all: wait for it to return
                last = e
                self._wait_for_network(e)
        raise last

    def _wait_for_network(self, error: Exception) -> None:
        for wait in NETWORK_WAITS:
            log.warning("network unavailable (%s); waiting %ss", _short(error), wait)
            time.sleep(wait)
            try:
                httpx.get(API.rsplit("/api", 1)[0], timeout=20)
                log.info("network is back")
                return
            except httpx.TransportError as e:
                error = e
        log.warning("network still down after ~34 min")

    def _scan_month(self, client, limiter, sub, month, brands, matcher, results) -> int:
        cfg = self.config
        k = int(cfg.get("posts_per_month_sample", 100))
        threads_cap = int(cfg.get("threads_per_brand_month", 5))
        comments_cap = int(cfg.get("comments_per_thread", 200))
        depth = int(cfg.get("max_comment_depth", 3))
        seed = str(cfg.get("seed", "behaviourlens"))
        stratum = f"{sub}:posts"
        stats = {b.brand_id: MonthStats() for b in brands}
        samples = {b.brand_id: Reservoir(k, seed, b.brand_id, stratum, month) for b in brands}
        n_posts = 0
        t0 = time.monotonic()
        for p in self._posts(client, limiter, sub, month):
            n_posts += 1
            if not is_post(p) or not usable(p):
                continue
            text = post_text(p)
            for brand_id in matcher.match(text):
                stats[brand_id].observe(text=text)
                samples[brand_id].offer(trim(p))
        query = f"arctic-scan:r/{sub}"
        for b in brands:
            if month in self.done_months(b.brand_id, stratum):
                continue
            res = samples[b.brand_id]
            weight = res.weight if res.items else None
            mentions: list[Mention] = []
            for p in res.items:
                m = map_item(p, brand_id=b.brand_id, query=query, run_id=self.run_id,
                             ingested_at=self.ingested_at, salt=self.salt, sample_weight=weight)
                if m:
                    mentions.append(m)
            row = MonthRow(stratum=stratum, month=month, stats=stats[b.brand_id],
                           n_kept=len(mentions))
            # comment threads of the most-discussed sampled posts (context, not counted)
            busiest = sorted((p for p in res.items if (p.get("num_comments") or 0) > 0),
                             key=lambda p: -(p.get("num_comments") or 0))[:threads_cap]
            for p in busiest:
                for c in self._thread(client, limiter, p["id"], comments_cap, depth):
                    cm = map_item(c, brand_id=b.brand_id, query=f"{query}:thread",
                                  run_id=self.run_id, ingested_at=self.ingested_at,
                                  salt=self.salt, thread_title=p.get("title"))
                    if cm:
                        mentions.append(cm)
            self.write_months(b, stratum, [(row, mentions)], results[b.brand_id])
        log.debug("r/%s %s scanned in %.0fs", sub, month, time.monotonic() - t0)
        return n_posts

    def _thread(self, client, limiter, post_id, cap, depth) -> list[dict]:
        try:
            res = request_json(client, "GET", f"{API}/comments/tree", limiter=limiter,
                               params={"link_id": f"t3_{post_id}", "limit": cap})
        except (httpx.HTTPStatusError, RetryableHTTPError, httpx.TransportError) as e:
            log.info("thread t3_%s unavailable: %s", post_id, e)
            return []
        return list(iter_comments(res.get("data"), depth))[:cap]


def _short(e: Exception | None) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        body = e.response.text[:120].replace("\n", " ")
        return f"HTTP {e.response.status_code} {body}".strip()
    return str(e)[:150]
