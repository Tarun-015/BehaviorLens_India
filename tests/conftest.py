from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr

from behaviourlens.settings import PROJECT_ROOT, Settings
from behaviourlens.storage import RawWriter, StateStore


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        config_dir=PROJECT_ROOT / "config",
        author_hash_salt=SecretStr("test-salt"),
        _env_file=None,
    )


@pytest.fixture
def state(settings: Settings):
    s = StateStore(settings.state_db)
    yield s
    s.close()


@pytest.fixture
def writer(settings: Settings, state: StateStore) -> RawWriter:
    return RawWriter(settings.raw_dir, state)


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
