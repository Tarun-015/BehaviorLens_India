"""Spend guards for metered APIs (YouTube: quota units per Pacific-time day).

`check(units)` is called *before* a request with the most it could cost; `record(...)` after,
with what it actually cost. Both the window cap (day/month) and the per-run cap are enforced.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from behaviourlens.storage.state import StateStore


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(
        self,
        state: StateStore,
        source: str,
        run_id: str,
        *,
        window_start: Callable[[], datetime],
        window_limit: float,
        run_limit: float | None = None,
        unit_cost: float = 0.0,
        measure: str = "units",  # "units" (quota) or "usd" (paid APIs)
    ):
        if measure not in {"units", "usd"}:
            raise ValueError("measure must be 'units' or 'usd'")
        self.state = state
        self.source = source
        self.run_id = run_id
        self.window_start = window_start
        self.window_limit = window_limit
        self.run_limit = run_limit
        self.unit_cost = unit_cost
        self.measure = measure

    def _amount(self, units: int, cost: float) -> float:
        return float(units) if self.measure == "units" else cost

    def used(self) -> tuple[float, float]:
        """(used in current window, used in this run), in this budget's measure."""
        w_units, w_cost = self.state.spend_since(self.source, self.window_start())
        r_units, r_cost = self.state.spend_since(
            self.source, datetime.fromtimestamp(0).astimezone(), run_id=self.run_id
        )
        return self._amount(w_units, w_cost), self._amount(r_units, r_cost)

    def check(self, max_units: int) -> None:
        planned = self._amount(max_units, max_units * self.unit_cost)
        window_used, run_used = self.used()
        if window_used + planned > self.window_limit:
            raise BudgetExceeded(
                f"{self.source}: window budget {self.window_limit} {self.measure} would be "
                f"exceeded (used {window_used:.3f}, next call up to {planned:.3f})"
            )
        if self.run_limit is not None and run_used + planned > self.run_limit:
            raise BudgetExceeded(
                f"{self.source}: run budget {self.run_limit} {self.measure} would be exceeded "
                f"(used {run_used:.3f}, next call up to {planned:.3f})"
            )

    def record(self, units: int, note: str = "") -> None:
        self.state.record_spend(
            self.source, self.run_id, units, cost_usd=units * self.unit_cost, note=note
        )
