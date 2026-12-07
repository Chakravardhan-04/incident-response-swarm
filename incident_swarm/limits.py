"""Hooks that enforce the caps the Swarm does not (R6): tool calls per request, node time."""

from __future__ import annotations

import time
from typing import Any

from strands.hooks import AfterNodeCallEvent, BeforeNodeCallEvent, BeforeToolCallEvent, HookProvider, HookRegistry

from .context import IncidentContext


class ToolLimitHook(HookProvider):
    """Cancel every tool call beyond the cap. Handoffs are capped by the Swarm's max_handoffs."""

    def __init__(self, ctx: IncidentContext) -> None:
        self._ctx = ctx

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self._before_tool)

    def _before_tool(self, event: BeforeToolCallEvent) -> None:
        if event.tool_use["name"] == "handoff_to_agent":
            return
        cap = self._ctx.settings.limits.max_tool_calls
        with self._ctx.lock:
            self._ctx.tool_calls += 1
            over = self._ctx.tool_calls > cap
        if over:
            self._ctx.hit_limit("max_tool_calls", cap=cap)
            event.cancel_tool = f"Tool call limit ({cap}) reached. Stop investigating and finish."


class SwarmLimitHook(HookProvider):
    """Swarm-level hook: stop starting nodes after a limit fired, and time each node."""

    def __init__(self, ctx: IncidentContext) -> None:
        self._ctx = ctx
        self._started: dict[str, float] = {}

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeNodeCallEvent, self._before_node)
        registry.add_callback(AfterNodeCallEvent, self._after_node)

    def _before_node(self, event: BeforeNodeCallEvent) -> None:
        if self._ctx.limit_hit:
            event.cancel_node = f"limit reached: {self._ctx.limit_hit}"
            return
        self._started[event.node_id] = time.monotonic()

    def _after_node(self, event: AfterNodeCallEvent) -> None:
        started = self._started.pop(event.node_id, None)
        if started is not None:
            elapsed = time.monotonic() - started
            self._ctx.node_durations[event.node_id] = max(self._ctx.node_durations.get(event.node_id, 0.0), elapsed)
