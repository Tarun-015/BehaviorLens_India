"""Month arithmetic, bounded random sampling and per-month counts.

Why: a big app gets thousands of reviews a week, so "take everything" lets the newest weeks drown
out the rest of the timeline. Instead every (brand, stratum, month) keeps:

  * full counts of everything scanned (MonthStats): volume and star mix stay exact;
  * a uniform random sample of at most k items (Reservoir): text for NLP, equal size per month.

Each kept item carries sample_weight = n_seen / n_kept so analyses can re-weight to true volume.
Sampling is seeded by (seed, brand, stratum, month), so re-running gives the same sample.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Generic, TypeVar

T = TypeVar("T")


def month_of(dt: datetime) -> str:
    """'YYYY-MM' in UTC."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC)
    return f"{dt.year:04d}-{dt.month:02d}"


def current_month() -> str:
    return month_of(datetime.now(UTC))


def month_start(month: str) -> datetime:
    y, m = (int(x) for x in month.split("-"))
    return datetime(y, m, 1, tzinfo=UTC)


def next_month(month: str) -> str:
    y, m = (int(x) for x in month.split("-"))
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


def months_between(start: str, end: str) -> Iterator[str]:
    """Inclusive, ascending."""
    m = start
    while m <= end:
        yield m
        m = next_month(m)


def _seed(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256("|".join(parts).encode()).digest()[:8], "big")


class Reservoir(Generic[T]):
    """Algorithm R: a uniform sample of at most k items from a stream of unknown length."""

    def __init__(self, k: int, *seed_parts: str):
        self.k = k
        self.n_seen = 0
        self.items: list[T] = []
        self._rng = random.Random(_seed(*seed_parts))

    def offer(self, item: T) -> None:
        self.n_seen += 1
        if len(self.items) < self.k:
            self.items.append(item)
            return
        j = self._rng.randrange(self.n_seen)
        if j < self.k:
            self.items[j] = item

    @property
    def weight(self) -> float:
        return self.n_seen / len(self.items) if self.items else 0.0


@dataclass
class MonthStats:
    n_seen: int = 0
    n_empty_text: int = 0
    n_developer_replies: int = 0
    stars: dict[int, int] = field(default_factory=lambda: dict.fromkeys(range(1, 6), 0))

    def observe(self, *, text: str | None, rating: int | None = None,
                has_reply: bool = False) -> None:
        self.n_seen += 1
        if not (text or "").strip():
            self.n_empty_text += 1
        if rating in self.stars:
            self.stars[rating] += 1
        if has_reply:
            self.n_developer_replies += 1

    def mean_rating(self) -> float | None:
        total = sum(self.stars.values())
        if not total:
            return None
        return sum(k * v for k, v in self.stars.items()) / total
