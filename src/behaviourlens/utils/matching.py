"""Keyword matching of brands in free text (Reddit), with word boundaries and exclusions.

Deliberately simple and high-precision: phrases like "Ola cab" rather than "ola". It is a
*candidate* filter; the Phase 2 relevance classifier measures what still slips through.
"""

from __future__ import annotations

import re

from behaviourlens.registry import Brand


def keyword_pattern(keyword: str) -> str:
    words = keyword.strip().split()
    if not words:
        raise ValueError("empty keyword")
    body = r"\s+".join(re.escape(w) for w in words)
    left = r"(?<!\w)" if words[0][0].isalnum() else ""
    right = r"(?!\w)" if words[-1][-1].isalnum() else ""
    return f"{left}{body}{right}"


class BrandMatcher:
    def __init__(self, brands: list[Brand]):
        self._brands: list[tuple[str, re.Pattern, re.Pattern | None]] = []
        all_terms: list[str] = []
        for b in brands:
            inc = [keyword_pattern(k) for k in b.keywords]
            all_terms.extend(inc)
            exc = [keyword_pattern(k) for k in b.exclude_terms]
            self._brands.append((
                b.brand_id,
                re.compile("|".join(inc), re.IGNORECASE),
                re.compile("|".join(exc), re.IGNORECASE) if exc else None,
            ))
        # one cheap pass first: most lines in a dump mention no brand at all
        self._any = re.compile("|".join(all_terms), re.IGNORECASE) if all_terms else None

    def match(self, text: str) -> list[str]:
        if not text or self._any is None or not self._any.search(text):
            return []
        hits = []
        for brand_id, inc, exc in self._brands:
            if inc.search(text) and not (exc and exc.search(text)):
                hits.append(brand_id)
        return hits
