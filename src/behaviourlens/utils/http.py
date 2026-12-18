"""HTTP with retries, backoff and client-side rate limiting."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

log = logging.getLogger(__name__)

MAX_SERVER_WAIT_S = 900


class RetryableHTTPError(Exception):
    """429 or 5xx: worth retrying after a pause."""


class RateLimiter:
    """Enforces a minimum interval between calls (simple, single-threaded)."""

    def __init__(self, min_interval_s: float):
        self.min_interval_s = min_interval_s
        self._last = 0.0

    def wait(self) -> None:
        delta = time.monotonic() - self._last
        if delta < self.min_interval_s:
            time.sleep(self.min_interval_s - delta)
        self._last = time.monotonic()


def build_client(headers: dict[str, str] | None = None, timeout_s: float = 30.0) -> httpx.Client:
    return httpx.Client(headers=headers or {}, timeout=timeout_s, follow_redirects=True)


def _server_wait_seconds(resp: httpx.Response) -> float | None:
    if "retry-after" in resp.headers:
        try:
            return float(resp.headers["retry-after"])
        except ValueError:
            return None
    if "x-ratelimit-reset" in resp.headers:  # Arctic Shift: seconds until reset
        try:
            return max(0.0, float(resp.headers["x-ratelimit-reset"]))
        except ValueError:
            return None
    return None


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    auth: httpx.Auth | tuple[str, str] | None = None,
    limiter: RateLimiter | None = None,
    max_attempts: int = 5,
) -> Any:
    """Return parsed JSON. Retries transport errors, 429 and 5xx; raises other 4xx at once."""
    if params:
        params = {k: v for k, v in params.items() if v is not None}
    for attempt in Retrying(
        retry=retry_if_exception_type((httpx.TransportError, RetryableHTTPError)),
        wait=wait_exponential_jitter(initial=1, max=60),
        stop=stop_after_attempt(max_attempts),
        reraise=True,
    ):
        with attempt:
            if limiter:
                limiter.wait()
            resp = client.request(method, url, params=params, data=data, auth=auth)
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = _server_wait_seconds(resp)
                if wait:
                    log.warning("%s %s -> %s; server asks to wait %.0fs", method, url,
                                resp.status_code, wait)
                    time.sleep(min(wait, MAX_SERVER_WAIT_S))
                raise RetryableHTTPError(f"{resp.status_code} from {url}")
            resp.raise_for_status()
            return resp.json()
    raise AssertionError("unreachable")
