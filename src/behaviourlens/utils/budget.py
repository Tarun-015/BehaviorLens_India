"""Quota guard for the YouTube Data API (units per Pacific-time day).

`check(units)` runs before a request with its cost; `record(units)` after it. Spend is logged in
SQLite, so the cap holds across runs on the same day.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from behaviourlens.storage.state import StateStore


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(self, state: StateStore, source: str, run_id: str, *,
                 window_start: Callable[[], datetime], window_limit: int):
        self.state = state
        self.source = source
        self.run_id = run_id
        self.window_start = window_start
        self.window_limit = window_limit

    def used(self) -> int:
        units, _ = self.state.spend_since(self.source, self.window_start())
        return units

    def check(self, units: int) -> None:
        used = self.used()
        if used + units > self.window_limit:
            raise BudgetExceeded(f"{self.source}: daily quota {self.window_limit} would be "
                                 f"exceeded (used {used}, next call {units})")

    def record(self, units: int, note: str = "") -> None:
        self.state.record_spend(self.source, self.run_id, units, note=note)
