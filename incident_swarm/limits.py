"""Hooks that enforce the caps the Swarm does not (R6): tool calls per request, node time."""

from __future__ import annotations

import time
from typing import Any

from strands.hooks import (
    AfterInvocationEvent,
    AfterNodeCallEvent,
    BeforeModelCallEvent,
    BeforeNodeCallEvent,
    BeforeToolCallEvent,
    HookProvider,
    HookRegistry,
)

from .context import IncidentContext

TOKEN_LIMIT = "max_total_tokens"


class TokenBudgetHook(HookProvider):
    """Per-request token budget over all agents together (checklist: per-request budgets).

    Strands adds a call's tokens to the agent's running total only after the after-model event, so the total is read at the
    start of the next model call and at the end of each agent turn. That counts every call once. When the total passes the
    cap the limit is recorded, the next model call is cancelled, tool calls are cancelled, and the Swarm starts no more nodes.
    At most one model call can run past the cap.
    """

    def __init__(self, ctx: IncidentContext) -> None:
        self._ctx = ctx

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeModelCallEvent, self._before_model)
        registry.add_callback(AfterInvocationEvent, self._after_invocation)

    def _before_model(self, event: BeforeModelCallEvent) -> None:
        self._sync(event.agent)
        if self._ctx.limit_hit == TOKEN_LIMIT:
            event.cancel = "Token budget reached. Finish now."

    def _after_invocation(self, event: AfterInvocationEvent) -> None:
        self._sync(event.agent)

    def _sync(self, agent: Any) -> None:
        ctx = self._ctx
        name = getattr(agent, "name", "unknown")
        usage = getattr(getattr(agent, "event_loop_metrics", None), "accumulated_usage", None)
        delta = ctx.usage.add(name, usage)
        if not any(delta.values()):
            return
        total = ctx.usage.total_tokens()
        ctx.audit.record(
            "model_call",
            **ctx.ids(),
            agent=name,
            input_tokens=delta["inputTokens"],
            output_tokens=delta["outputTokens"],
            cache_read_tokens=delta["cacheReadInputTokens"],
            request_total_tokens=total,
        )
        cap = ctx.settings.limits.max_total_tokens
        if cap and total > cap:
            ctx.hit_limit(TOKEN_LIMIT, cap=cap, used=total)


class ToolLimitHook(HookProvider):
    """Cancel every tool call beyond the cap. Handoffs are capped by the Swarm's max_handoffs."""

    def __init__(self, ctx: IncidentContext) -> None:
        self._ctx = ctx

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self._before_tool)

    def _before_tool(self, event: BeforeToolCallEvent) -> None:
        if event.tool_use["name"] == "handoff_to_agent":
            return
        if self._ctx.limit_hit == TOKEN_LIMIT:
            event.cancel_tool = "Token budget reached. Stop investigating and finish."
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
