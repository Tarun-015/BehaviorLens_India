"""Canonical `Mention` schema shared by every source.

Every adapter maps its native payload into this one shape. The raw layer stores it together
with the original payload (`raw_json`, minus personal fields) so later stages can be replayed.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from enum import StrEnum

import polars as pl
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Source(StrEnum):
    PLAYSTORE = "playstore"
    YOUTUBE = "youtube"
    REDDIT = "reddit"


def make_mention_id(source: Source | str, native_id: str, brand_id: str) -> str:
    """Deterministic id of an (item, brand) pair.

    The brand is part of the id because one item can concern two brands ("Zepto vs Blinkit"),
    and each brand needs its own row. For text-level work, dedup on (source, native_id).
    """
    return hashlib.sha256(f"{source}:{native_id}:{brand_id}".encode()).hexdigest()[:32]


def hash_author(author: str | None, salt: str) -> str | None:
    """Salted one-way hash so we can count repeat authors without storing who they are."""
    if not author:
        return None
    return hashlib.sha256(f"{salt}:{author}".encode()).hexdigest()[:24]


def to_utc(value: datetime) -> datetime:
    """Naive datetimes are treated as UTC unless the adapter converted them first."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class Mention(BaseModel):
    model_config = ConfigDict(frozen=True)

    mention_id: str
    source: Source
    native_id: str
    brand_id: str  # brand whose query/listing produced this item, not a verified mention
    text: str
    title: str | None = None  # video title (YouTube) or post title (Reddit)
    created_at: datetime
    rating: int | None = Field(default=None, ge=1, le=5)  # Play Store stars only
    like_count: int = 0
    reply_count: int | None = None
    author_hash: str | None = None
    lang_hint: str | None = None  # what the source claims, not our language ID
    url: str | None = None
    parent_id: str | None = None  # video id or Reddit post id
    app_version: str | None = None
    developer_reply: str | None = None
    query: str | None = None  # the search query or listing that found it
    sample_weight: float | None = None  # n_seen / n_kept for its (stratum, month); None = unsampled
    ingest_run_id: str
    ingested_at: datetime
    raw_json: str

    @field_validator("text")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text must not be empty")
        return v

    @field_validator("created_at", "ingested_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return to_utc(v)

    def to_row(self) -> dict:
        row = self.model_dump()
        row["source"] = self.source.value
        return row


POLARS_SCHEMA: dict[str, pl.DataType] = {
    "mention_id": pl.Utf8,
    "source": pl.Utf8,
    "native_id": pl.Utf8,
    "brand_id": pl.Utf8,
    "text": pl.Utf8,
    "title": pl.Utf8,
    "created_at": pl.Datetime("us", "UTC"),
    "rating": pl.Int8,
    "like_count": pl.Int64,
    "reply_count": pl.Int64,
    "author_hash": pl.Utf8,
    "lang_hint": pl.Utf8,
    "url": pl.Utf8,
    "parent_id": pl.Utf8,
    "app_version": pl.Utf8,
    "developer_reply": pl.Utf8,
    "query": pl.Utf8,
    "sample_weight": pl.Float64,
    "ingest_run_id": pl.Utf8,
    "ingested_at": pl.Datetime("us", "UTC"),
    "raw_json": pl.Utf8,
}
