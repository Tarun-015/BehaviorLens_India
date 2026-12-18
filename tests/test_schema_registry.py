from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from behaviourlens.registry import Brand, Registry
from behaviourlens.schema import Mention, Source, hash_author, make_mention_id
from behaviourlens.settings import PROJECT_ROOT


def _mention(**kw) -> Mention:
    base = dict(
        mention_id=make_mention_id(Source.REDDIT, "t3_1", "zomato"), source=Source.REDDIT,
        native_id="t3_1",
        brand_id="zomato", text=" hello ", created_at=datetime(2026, 1, 1, tzinfo=UTC),
        ingest_run_id="r", ingested_at=datetime(2026, 1, 2, tzinfo=UTC), raw_json="{}",
    )
    base.update(kw)
    return Mention(**base)


def test_mention_id_is_deterministic_and_scoped_by_source_and_brand():
    assert make_mention_id("reddit", "42", "zepto") == make_mention_id(Source.REDDIT, "42", "zepto")
    assert make_mention_id("reddit", "42", "zepto") != make_mention_id("youtube", "42", "zepto")
    assert make_mention_id("reddit", "42", "zepto") != make_mention_id("reddit", "42", "blinkit")


def test_author_hash_depends_on_salt():
    assert hash_author("alice", "a") != hash_author("alice", "b")
    assert hash_author(None, "a") is None


def test_text_is_stripped_and_required():
    assert _mention().text == "hello"
    with pytest.raises(ValidationError):
        _mention(text="   ")


def test_datetimes_normalised_to_utc():
    ist = timezone(timedelta(hours=5, minutes=30))
    m = _mention(created_at=datetime(2026, 1, 1, 10, 0, tzinfo=ist))
    assert m.created_at == datetime(2026, 1, 1, 4, 30, tzinfo=UTC)


def test_rating_bounds():
    with pytest.raises(ValidationError):
        _mention(rating=6)


def test_registry_loads_all_brands():
    reg = Registry.load(PROJECT_ROOT / "config" / "brands.yaml")
    assert len(reg) == 25
    assert not {"eatsure", "mobikwik", "vedantu", "abhibus"} & {b.brand_id for b in reg.select()}
    assert {b.category for b in reg.select()} == {
        "food_delivery", "quick_commerce", "ecommerce", "fintech", "edtech", "mobility", "travel"
    }
    assert len(reg.select(category="quick_commerce")) == 5
    assert len(reg.select(category="food_delivery")) == 2


def test_registry_rejects_duplicates_and_bad_category():
    b = Brand(brand_id="a", name="A", category="fintech", keywords=["a"])
    with pytest.raises(ValueError):
        Registry([b, b])
    with pytest.raises(ValidationError):
        Brand(brand_id="b", name="B", category="crypto", keywords=["b"])
