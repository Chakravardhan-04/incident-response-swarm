"""Token totals and a cost estimate for one request (checklist: per-request budget, cost per outcome)."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from .config import Settings

CACHE_READ_FACTOR = 0.1  # cached input tokens are billed at about 10 % of the input price
CACHE_WRITE_FACTOR = 1.25  # writing to the cache costs about 25 % more than a normal input token


def _n(usage: Mapping[str, Any] | None, key: str) -> int:
    value = (usage or {}).get(key, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def total_tokens(usage: Mapping[str, Any] | None) -> int:
    """Every token the model processed, cache reads and writes included."""
    keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens")
    return sum(_n(usage, k) for k in keys)


def estimate_cost_usd(usage: Mapping[str, Any] | None, settings: Settings) -> float:
    """Estimated model cost in USD. An estimate from configured prices, not an invoice."""
    inp = _n(usage, "inputTokens") + _n(usage, "cacheReadInputTokens") * CACHE_READ_FACTOR
    inp += _n(usage, "cacheWriteInputTokens") * CACHE_WRITE_FACTOR
    cost = inp * settings.price_input_per_mtok + _n(usage, "outputTokens") * settings.price_output_per_mtok
    return round(cost / 1_000_000, 6)


def usage_summary(usage: Mapping[str, Any] | None, settings: Settings) -> dict[str, Any]:
    return {
        "input_tokens": _n(usage, "inputTokens"),
        "output_tokens": _n(usage, "outputTokens"),
        "cache_read_tokens": _n(usage, "cacheReadInputTokens"),
        "cache_write_tokens": _n(usage, "cacheWriteInputTokens"),
        "total_tokens": total_tokens(usage),
        "est_cost_usd": estimate_cost_usd(usage, settings),
    }


_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens")


class UsageTracker:
    """Adds up the tokens of every model call in ONE request, across all agents (`model_calls` counts calls that used tokens).

    Each agent reports a running total, so the tracker keeps the last total per agent and adds only the difference.
    Thread-safe: hooks of different agents may run on different threads.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, dict[str, int]] = {}
        self._totals = dict.fromkeys(_KEYS, 0)
        self.model_calls = 0

    def add(self, agent: str, running_total: Mapping[str, Any] | None) -> dict[str, int]:
        """Record one model call. `running_total` is the agent's accumulated usage. Returns the tokens this call added."""
        now = {k: _n(running_total, k) for k in _KEYS}
        with self._lock:
            before = self._last.get(agent, dict.fromkeys(_KEYS, 0))
            # A total that went down means the agent's counters were reset, so the new value is all new usage.
            delta = {k: now[k] - before[k] if now[k] >= before[k] else now[k] for k in _KEYS}
            self._last[agent] = now
            for k, v in delta.items():
                self._totals[k] += v
            if any(delta.values()):  # a cancelled or failed call used no tokens and is not a billed call
                self.model_calls += 1
        return delta

    def totals(self) -> dict[str, int]:
        with self._lock:
            return dict(self._totals)

    def total_tokens(self) -> int:
        return total_tokens(self.totals())
