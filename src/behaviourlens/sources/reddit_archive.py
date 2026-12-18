"""Historical Reddit posts + their comment threads via the Arctic Shift API.

Arctic Shift (https://github.com/ArthurHeitmann/arctic_shift) re-publishes the Reddit archive
(Pushshift era + later collection) with a free, unauthenticated API. It is one person's project
with no uptime guarantee: keep the request rate low and expect outages.

Flow, per brand x subreddit x keyword x month (oldest first, from `start_month`):
  1. /api/posts/search?subreddit=..&query=..&after=..&before=..&sort=asc&limit=100
  2. keep posts whose title/body really match the brand (word boundaries + exclusions),
     at most `posts_per_window` per month, so busy months don't swamp the timeline
  3. for up to `threads_per_window` of them, read the comment tree (/api/comments/tree)

Keyword search is not supported on very active subreddits (r/india may be one). When the API
refuses, that subreddit is skipped with a note: use `bl reddit-dump` with its dump file instead.
Finished windows are remembered, so re-runs continue where they stopped.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import httpx

from behaviourlens.registry import Brand
from behaviourlens.schema import Mention, Source
from behaviourlens.sources.base import SourceAdapter
from behaviourlens.sources.reddit_common import is_post, iter_comments, map_item, post_text
from behaviourlens.utils.http import RateLimiter, RetryableHTTPError, build_client, request_json
from behaviourlens.utils.matching import BrandMatcher
from behaviourlens.utils.timeline import current_month, month_start, months_between, next_month

log = logging.getLogger(__name__)

API = "https://arctic-shift.photon-reddit.com/api"


class RedditArchiveAdapter(SourceAdapter):
    source = Source.REDDIT

    def subreddits_for(self, brand: Brand) -> list[str]:
        if brand.subreddits:
            return brand.subreddits
        return self.config.get("category_subreddits", {}).get(brand.category, ["india"])

    def fetch(self, brand: Brand, limit: int) -> Iterator[Mention]:
        cfg = self.config
        start = str(cfg.get("start_month", "2020-01"))
        end = cfg.get("end_month") or current_month()
        posts_cap = int(cfg.get("posts_per_window", 40))
        threads_cap = int(cfg.get("threads_per_window", 10))
        comments_cap = int(cfg.get("comments_per_thread", 200))
        depth = int(cfg.get("max_comment_depth", 3))
        max_keywords = int(cfg.get("max_keywords", 3))
        matcher = BrandMatcher([brand])
        limiter = RateLimiter(float(cfg.get("min_interval_seconds", 1.5)))
        headers = {"User-Agent": self.settings.http_user_agent}
        count = 0

        with build_client(headers=headers, timeout_s=60) as client:
            for sub in self.subreddits_for(brand):
                refused = False
                for kw in brand.keywords[:max_keywords]:
                    if refused:
                        break
                    for month in months_between(start, end):
                        if month == current_month():
                            continue  # month not over yet
                        done_key = f"window:{sub}:{kw}:{month}"
                        if self.state.get_cursor(self.source.value, brand.brand_id, done_key):
                            continue
                        try:
                            posts = self._posts(client, limiter, sub, kw, month, posts_cap,
                                                matcher)
                        except (httpx.HTTPStatusError, RetryableHTTPError) as e:
                            log.warning("r/%s %r: search refused or failing (%s); skipping this "
                                        "subreddit. Use `bl reddit-dump` for it.", sub, kw, e)
                            refused = True
                            break
                        query = f"arctic:r/{sub}:{kw}"
                        threads = 0
                        for p in posts:
                            m = map_item(p, brand_id=brand.brand_id, query=query,
                                         run_id=self.run_id, ingested_at=self.ingested_at,
                                         salt=self.salt)
                            if m:
                                yield m
                                count += 1
                            if (p.get("num_comments") or 0) > 0 and threads < threads_cap:
                                threads += 1
                                for c in self._thread(client, limiter, p["id"], comments_cap,
                                                      depth):
                                    cm = map_item(c, brand_id=brand.brand_id,
                                                  query=f"{query}:thread", run_id=self.run_id,
                                                  ingested_at=self.ingested_at, salt=self.salt,
                                                  thread_title=p.get("title"))
                                    if cm:
                                        yield cm
                                        count += 1
                            if count >= limit:
                                return
                        self.stage_cursor(brand.brand_id, done_key, "1")

    def _posts(self, client, limiter, sub, kw, month, cap, matcher) -> list[dict]:
        after = int(month_start(month).timestamp())
        before = int(month_start(next_month(month)).timestamp())
        kept: dict[str, dict] = {}
        while len(kept) < cap:
            res = request_json(client, "GET", f"{API}/posts/search", limiter=limiter, params={
                "subreddit": sub, "query": kw, "after": after, "before": before,
                "sort": "asc", "limit": 100,
            })
            batch = res.get("data") or []
            for p in batch:
                if is_post(p) and matcher.match(post_text(p)):
                    kept.setdefault(p["id"], p)
                    if len(kept) >= cap:
                        break
            if len(batch) < 100:
                break
            last = int(float(batch[-1]["created_utc"]))
            if last <= after:  # 100+ posts in one second: give up on this window rather than loop
                break
            after = last
        return list(kept.values())

    def _thread(self, client, limiter, post_id, cap, depth) -> list[dict]:
        try:
            res = request_json(client, "GET", f"{API}/comments/tree", limiter=limiter,
                               params={"link_id": f"t3_{post_id}", "limit": cap})
        except (httpx.HTTPStatusError, RetryableHTTPError) as e:
            log.info("thread t3_%s unavailable: %s", post_id, e)
            return []
        return list(iter_comments(res.get("data"), depth))[:cap]
