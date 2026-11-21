"""Общий ограничитель запросов к API (token bucket).

Все обращения к журналу идут через один лимитер (~5 запросов/с),
чтобы поведение бота не походило на атаку и DDoS-Guard не блокировал IP.
"""

from __future__ import annotations

import asyncio
from time import monotonic


class RateLimiter:
    """Не более `rate` запросов в секунду, всплеск до `burst`."""

    def __init__(self, rate: float = 5.0, burst: int = 5) -> None:
        if rate <= 0:
            raise ValueError("rate должен быть > 0")
        self._rate = float(rate)
        self._burst = float(max(1, burst))
        self._tokens = float(max(1, burst))
        self._updated = monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = monotonic()
                self._tokens = min(
                    self._burst, self._tokens + (now - self._updated) * self._rate
                )
                self._updated = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                wait = (1.0 - self._tokens) / self._rate
            await asyncio.sleep(wait)
