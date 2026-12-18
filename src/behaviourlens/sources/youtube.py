"""YouTube comments on *reviewer* videos, spread across a timeline (YouTube Data API v3).

Most brands don't run review channels; the useful comments sit under independent creators'
"Zepto review", "Blinkit vs Zepto", "PhonePe problem" videos. So we search by query, not by
channel, one search window per year (or half-year) from `start_year`, so the sample is spread
over time instead of piling up on this year's videos.

Quota: search = 100 units, one page of up to 100 comments = 1 unit; free default 10,000 units per
Pacific-time day. Finished (query, window) pairs are remembered, so when the quota runs out the
next day's run continues where it stopped.

Caveats kept in the data for later analysis:
  * `created_at` is the comment's date; the video's own date and channel are in raw_json.
  * A comment found via one brand's query may be about another brand; NLP decides that later.
  * Official brand channels can appear in results; channelId is in raw_json for filtering.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx

from behaviourlens.registry import Brand
from behaviourlens.schema import Mention, Source, hash_author, make_mention_id
from behaviourlens.sources.base import SourceAdapter
from behaviourlens.utils.budget import Budget, BudgetExceeded
from behaviourlens.utils.http import RateLimiter, build_client, request_json

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/youtube/v3"
SEARCH_COST = 100
COMMENTS_PAGE_COST = 1
_PT = ZoneInfo("America/Los_Angeles")


def _pacific_midnight() -> datetime:
    now = datetime.now(_PT)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


_QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"}


def _error_reason(resp: httpx.Response) -> str | None:
    try:
        return resp.json()["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def _raise_if_quota(e: httpx.HTTPStatusError) -> None:
    reason = _error_reason(e.response)
    if e.response.status_code == 403 and reason in _QUOTA_REASONS:
        raise BudgetExceeded(f"youtube: Google reports {reason}; resume after quota reset") from e


def windows(start_year: int, months_per_window: int = 12,
            now: datetime | None = None) -> list[tuple[str, datetime, datetime]]:
    """(label, start, end) windows from start_year to now, oldest first."""
    now = now or datetime.now(UTC)
    if 12 % months_per_window:
        raise ValueError("months_per_window must divide 12")
    out = []
    y, m = start_year, 1
    while datetime(y, m, 1, tzinfo=UTC) < now:
        start = datetime(y, m, 1, tzinfo=UTC)
        em = m + months_per_window
        end = datetime(y + (em > 12), (em - 1) % 12 + 1, 1, tzinfo=UTC)
        label = f"{y}" if months_per_window == 12 else f"{y}-{m:02d}"
        out.append((label, start, min(end, now)))
        y, m = end.year, end.month
    return out


def map_comment(
    thread: dict, *, brand_id: str, video: dict, query: str, run_id: str,
    ingested_at: datetime, salt: str,
) -> Mention | None:
    top = thread["snippet"]["topLevelComment"]
    s = top["snippet"]
    text = (s.get("textOriginal") or s.get("textDisplay") or "").strip()
    if not text:
        return None
    video_id = s.get("videoId") or thread["snippet"].get("videoId")
    author = (s.get("authorChannelId") or {}).get("value") or s.get("authorDisplayName")
    raw = {
        "id": top["id"], "videoId": video_id, "publishedAt": s.get("publishedAt"),
        "updatedAt": s.get("updatedAt"), "likeCount": s.get("likeCount"),
        "totalReplyCount": thread["snippet"].get("totalReplyCount"), "textOriginal": text,
        "video": video,
    }
    return Mention(
        mention_id=make_mention_id(Source.YOUTUBE, top["id"], brand_id),
        source=Source.YOUTUBE,
        native_id=top["id"],
        brand_id=brand_id,
        text=text,
        title=video.get("title"),
        created_at=datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00")),
        like_count=int(s.get("likeCount") or 0),
        reply_count=int(thread["snippet"].get("totalReplyCount") or 0),
        author_hash=hash_author(author, salt),
        url=f"https://www.youtube.com/watch?v={video_id}&lc={top['id']}",
        parent_id=video_id,
        query=query,
        ingest_run_id=run_id,
        ingested_at=ingested_at,
        raw_json=json.dumps(raw, ensure_ascii=False),
    )


class YouTubeAdapter(SourceAdapter):
    source = Source.YOUTUBE

    def is_configured(self) -> tuple[bool, str]:
        if not self.settings.youtube_api_key:
            return False, "YOUTUBE_API_KEY missing in .env"
        return True, "API key present"

    def _budget(self) -> Budget:
        daily = int(self.config.get("daily_quota_units", 10_000))
        reserve = int(self.config.get("quota_reserve_units", 500))
        return Budget(self.state, self.source.value, self.run_id,
                      window_start=_pacific_midnight, window_limit=daily - reserve,
                      measure="units")

    def queries_for(self, brand: Brand) -> list[str]:
        if brand.youtube_queries:
            return brand.youtube_queries
        templates = self.config.get("query_templates", ["{name} review"])
        return [t.format(name=brand.name) for t in templates]

    def fetch(self, brand: Brand, limit: int) -> Iterator[Mention]:
        key = self.settings.youtube_api_key.get_secret_value()
        budget = self._budget()
        limiter = RateLimiter(0.2)
        videos_per_window = int(self.config.get("videos_per_window", 5))
        max_per_video = int(self.config.get("max_comments_per_video", 200))
        comment_order = self.config.get("comment_order", "relevance")
        wins = windows(int(self.config.get("start_year", 2020)),
                       int(self.config.get("months_per_window", 12)))
        seen_videos: set[str] = set()
        count = 0

        with build_client() as client:
            for q in self.queries_for(brand):
                for label, w_start, w_end in wins:
                    done_key = f"window:{q}:{label}"
                    if self.state.get_cursor(self.source.value, brand.brand_id, done_key):
                        continue
                    budget.check(SEARCH_COST)
                    try:
                        res = self._search(client, limiter, {
                            "key": key, "part": "snippet", "q": q, "type": "video",
                            "regionCode": self.config.get("region_code", "IN"),
                            "relevanceLanguage": self.config.get("relevance_language"),
                            "maxResults": min(50, videos_per_window), "order": "relevance",
                            "publishedAfter": w_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "publishedBefore": w_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        })
                    except httpx.HTTPStatusError as e:
                        _raise_if_quota(e)
                        raise
                    budget.record(SEARCH_COST, note=f"search:{q}:{label}")
                    for it in res.get("items", []):
                        video_id = it["id"].get("videoId")
                        if not video_id or video_id in seen_videos:
                            continue
                        seen_videos.add(video_id)
                        sn = it["snippet"]
                        video = {"id": video_id, "title": sn.get("title"),
                                 "publishedAt": sn.get("publishedAt"),
                                 "channelId": sn.get("channelId"),
                                 "channelTitle": sn.get("channelTitle"), "window": label}
                        for m in self._comments(client, key, budget, limiter, video,
                                                max_per_video, comment_order, brand, q):
                            yield m
                            count += 1
                            if count >= limit:
                                return
                    # every video of this window is fully read: safe to mark it done
                    self.stage_cursor(brand.brand_id, done_key, "1")

    def _search(self, client, limiter, params):
        return request_json(client, "GET", f"{API}/search", limiter=limiter, params=params)

    def _comments(self, client, key, budget, limiter, video, max_per_video, order, brand, q):
        got, token = 0, None
        while got < max_per_video:
            budget.check(COMMENTS_PAGE_COST)
            try:
                page = request_json(client, "GET", f"{API}/commentThreads", limiter=limiter,
                                    params={"key": key, "part": "snippet",
                                            "videoId": video["id"], "maxResults": 100,
                                            "order": order, "textFormat": "plainText",
                                            "pageToken": token})
            except httpx.HTTPStatusError as e:
                _raise_if_quota(e)
                if e.response.status_code in (403, 404):
                    log.info("video %s: comments unavailable (%s)", video["id"],
                             e.response.status_code)
                    budget.record(COMMENTS_PAGE_COST, note=f"denied:{video['id']}")
                    return
                raise
            budget.record(COMMENTS_PAGE_COST, note=f"comments:{video['id']}")
            for thread in page.get("items", []):
                m = map_comment(thread, brand_id=brand.brand_id, video=video, query=q,
                                run_id=self.run_id, ingested_at=self.ingested_at, salt=self.salt)
                if m:
                    yield m
                    got += 1
                    if got >= max_per_video:
                        return
            token = page.get("nextPageToken")
            if not token:
                return
