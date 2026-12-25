"""Token totals and a cost estimate for one request (checklist: per-request budget, cost per outcome)."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

from .config import Settings

_KEYS = ("inputTokens", "outputTokens")


def _n(usage: Mapping[str, Any] | None, key: str) -> int:
    value = (usage or {}).get(key, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def total_tokens(usage: Mapping[str, Any] | None) -> int:
    """Every token the model processed (input and output)."""
    return sum(_n(usage, k) for k in _KEYS)


def estimate_cost_usd(usage: Mapping[str, Any] | None, settings: Settings) -> float:
    """Estimated model cost in USD. An estimate from configured prices, not an invoice."""
    cost = _n(usage, "inputTokens") * settings.price_input_per_mtok + _n(usage, "outputTokens") * settings.price_output_per_mtok
    return round(cost / 1_000_000, 6)


def usage_summary(usage: Mapping[str, Any] | None, settings: Settings) -> dict[str, Any]:
    return {
        "input_tokens": _n(usage, "inputTokens"),
        "output_tokens": _n(usage, "outputTokens"),
        "total_tokens": total_tokens(usage),
        "est_cost_usd": estimate_cost_usd(usage, settings),
    }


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
