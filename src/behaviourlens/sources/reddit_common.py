"""Mapping shared by both Reddit archive routes (Arctic Shift API and dump files).

Both serve Reddit's own JSON objects, so one mapper covers them. Old Pushshift-era dumps
sometimes store `created_utc` as a string and omit `name`; both are handled.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime

from behaviourlens.schema import Mention, Source, hash_author, make_mention_id

REMOVED = {"[deleted]", "[removed]", ""}
BOT_AUTHORS = {"AutoModerator"}
POST_FIELDS = ("id", "subreddit", "title", "selftext", "created_utc", "score", "num_comments",
               "permalink", "link_flair_text", "over_18", "_meta")
COMMENT_FIELDS = ("id", "subreddit", "body", "created_utc", "score", "link_id", "parent_id",
                  "permalink", "_meta")


def created(obj: dict) -> datetime:
    return datetime.fromtimestamp(float(obj["created_utc"]), tz=UTC)


def is_post(obj: dict) -> bool:
    return "title" in obj and "body" not in obj


def post_text(p: dict) -> str:
    title = (p.get("title") or "").strip()
    body = (p.get("selftext") or "").strip()
    if body in REMOVED:
        body = ""
    return f"{title}\n\n{body}".strip() if body else title


def comment_text(c: dict) -> str:
    body = (c.get("body") or "").strip()
    return "" if body in REMOVED else body


def usable(obj: dict) -> bool:
    if obj.get("author") in BOT_AUTHORS:
        return False
    text = post_text(obj) if is_post(obj) else comment_text(obj)
    return bool(text)


def trim(obj: dict) -> dict:
    keep = POST_FIELDS if is_post(obj) else COMMENT_FIELDS
    out = {k: obj.get(k) for k in keep if k in obj}
    out["author"] = obj.get("author")  # hashed at mapping time, never stored raw
    return out


def _permalink(obj: dict) -> str | None:
    link = obj.get("permalink")
    if link:
        return f"https://www.reddit.com{link}"
    if is_post(obj) and obj.get("subreddit"):
        return f"https://www.reddit.com/r/{obj['subreddit']}/comments/{obj['id']}/"
    return None


def map_item(obj: dict, *, brand_id: str, query: str, run_id: str, ingested_at: datetime,
             salt: str, thread_title: str | None = None,
             sample_weight: float | None = None) -> Mention | None:
    post = is_post(obj)
    text = post_text(obj) if post else comment_text(obj)
    if not text:
        return None
    native_id = f"{'t3' if post else 't1'}_{obj['id']}"
    parent = None if post else (obj.get("link_id") or None)
    raw = {k: v for k, v in obj.items() if k != "author"}
    return Mention(
        mention_id=make_mention_id(Source.REDDIT, native_id, brand_id),
        source=Source.REDDIT,
        native_id=native_id,
        brand_id=brand_id,
        text=text,
        title=(obj.get("title") if post else thread_title),
        created_at=created(obj),
        like_count=int(obj.get("score") or 0),
        reply_count=obj.get("num_comments") if post else None,
        author_hash=hash_author(obj.get("author"), salt),
        url=_permalink(obj),
        parent_id=parent,
        query=query,
        sample_weight=sample_weight,
        ingest_run_id=run_id,
        ingested_at=ingested_at,
        raw_json=json.dumps(raw, ensure_ascii=False, default=str),
    )


def iter_comments(children, max_depth: int, depth: int = 0) -> Iterator[dict]:
    """Walk a Reddit-style comment tree, skipping 'more' stubs."""
    for child in children or []:
        if child.get("kind") != "t1":
            continue
        data = child["data"]
        yield data
        if depth >= max_depth:
            continue
        replies = data.get("replies")
        if isinstance(replies, dict):
            yield from iter_comments(replies.get("data", {}).get("children"), max_depth,
                                     depth + 1)
        elif isinstance(replies, list):
            yield from iter_comments(replies, max_depth, depth + 1)
