from collections import Counter
from datetime import UTC, datetime

from behaviourlens.registry import Registry
from behaviourlens.settings import PROJECT_ROOT
from behaviourlens.sources.youtube import windows
from behaviourlens.utils.matching import BrandMatcher
from behaviourlens.utils.timeline import (
    MonthStats,
    Reservoir,
    month_of,
    months_between,
    next_month,
)

REG = Registry.load(PROJECT_ROOT / "config" / "brands.yaml")


def test_month_helpers():
    assert next_month("2025-12") == "2026-01"
    assert list(months_between("2025-11", "2026-02")) == ["2025-11", "2025-12", "2026-01",
                                                           "2026-02"]
    assert month_of(datetime(2026, 1, 31, 23, 0, tzinfo=UTC)) == "2026-01"


def test_reservoir_caps_weights_and_is_reproducible():
    a = Reservoir(10, "seed", "zomato", "en", "2025-01")
    b = Reservoir(10, "seed", "zomato", "en", "2025-01")
    for i in range(1000):
        a.offer(i)
        b.offer(i)
    assert len(a.items) == 10 and a.n_seen == 1000 and a.weight == 100
    assert a.items == b.items
    small = Reservoir(10, "s")
    for i in range(3):
        small.offer(i)
    assert small.items == [0, 1, 2] and small.weight == 1


def test_reservoir_is_roughly_uniform():
    hits: Counter = Counter()
    for trial in range(400):
        r = Reservoir(5, "s", str(trial))
        for i in range(50):
            r.offer(i // 10)  # 5 equal-size blocks
        hits.update(r.items)
    expected = 400 * 5 / 5
    assert all(abs(hits[b] - expected) < 0.2 * expected for b in range(5))


def test_month_stats():
    s = MonthStats()
    for r in (1, 1, 5, None):
        s.observe(text="x", rating=r)
    s.observe(text="  ", rating=3, has_reply=True)
    assert s.n_seen == 5 and s.n_empty_text == 1 and s.n_developer_replies == 1
    assert s.stars[1] == 2 and s.mean_rating() == (1 + 1 + 5 + 3) / 4


def test_brand_matching_precision_rules():
    m = BrandMatcher(REG.select())
    assert m.match("Ola cab driver cancelled again") == ["ola"]
    assert m.match("ola amigo, que tal") == []
    assert m.match("my Ola Electric scooter and the Ola cab app") == []  # exclusion wins
    assert m.match("Grofers delivered late in 2020") == ["blinkit"]
    assert m.match("BYJU'S refund still pending") == ["byjus"]
    assert set(m.match("Zepto vs Blinkit for fruits?")) == {"zepto", "blinkit"}
    assert m.match("zeptonow.com is down") == []  # whole words only
    assert m.match("street cred matters") == []


def test_youtube_windows():
    now = datetime(2026, 12, 18, tzinfo=UTC)
    w = windows(2024, 12, now=now)
    assert [x[0] for x in w] == ["2024", "2025", "2026"]
    assert w[-1][2] == now
    halves = windows(2026, 6, now=now)
    assert [x[0] for x in halves] == ["2026-01", "2026-07"]
