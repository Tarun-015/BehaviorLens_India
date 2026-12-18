"""Brand registry: the single place that says which brands exist and how to find them."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

CATEGORIES = {
    "food_delivery",
    "quick_commerce",
    "ecommerce",
    "fintech",
    "edtech",
    "mobility",
    "travel",
}


class Brand(BaseModel):
    brand_id: str
    name: str
    category: str
    parent_company: str | None = None
    hq_country: str = "India"
    playstore_package: str | None = None
    playstore_verified: bool = False
    # Per-brand overrides of sources.yaml `playstore:` (None = use the source default).
    # Huge apps can't be paged back as far as small ones before Google throttles the IP.
    playstore_start_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    playstore_max_pages: int | None = Field(default=None, gt=0)
    keywords: list[str] = Field(min_length=1)
    exclude_terms: list[str] = []
    youtube_queries: list[str] = []
    subreddits: list[str] = []
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Brand:
        if self.category not in CATEGORIES:
            raise ValueError(f"{self.brand_id}: unknown category {self.category!r}")
        return self


class Registry:
    def __init__(self, brands: list[Brand]):
        ids = [b.brand_id for b in brands]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate brand_id(s): {sorted(dupes)}")
        self._brands = {b.brand_id: b for b in brands}

    @classmethod
    def load(cls, path: Path) -> Registry:
        with path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return cls([Brand(**b) for b in data["brands"]])

    def __len__(self) -> int:
        return len(self._brands)

    def get(self, brand_id: str) -> Brand:
        try:
            return self._brands[brand_id]
        except KeyError:
            raise KeyError(f"unknown brand_id {brand_id!r}") from None

    def select(
        self, brand_ids: list[str] | None = None, category: str | None = None
    ) -> list[Brand]:
        brands = list(self._brands.values())
        if brand_ids:
            brands = [self.get(b) for b in brand_ids]
        if category:
            if category not in CATEGORIES:
                raise ValueError(f"unknown category {category!r}; choose from {sorted(CATEGORIES)}")
            brands = [b for b in brands if b.category == category]
        return brands
