"""Hooks that enforce the caps the Swarm does not (R6): tool calls per request and per agent turn, tokens, node time."""

from __future__ import annotations

import time
from typing import Any

from strands.hooks import (
    AfterInvocationEvent,
    AfterNodeCallEvent,
    BeforeInvocationEvent,
    BeforeModelCallEvent,
    BeforeNodeCallEvent,
    BeforeToolCallEvent,
    HookProvider,
    HookRegistry,
)

from .context import IncidentContext
from .telemetry_tools import TELEMETRY_TOOLS

TOKEN_LIMIT = "max_total_tokens"
PLANNER = "remediation_planner"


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
            request_total_tokens=total,
        )
        cap = ctx.settings.limits.max_total_tokens
        if cap and total > cap:
            ctx.hit_limit(TOKEN_LIMIT, cap=cap, used=total)


class ToolLimitHook(HookProvider):
    """Cancel tool calls beyond the caps. Handoffs are capped by the Swarm's max_handoffs.

    Per turn: an agent may make `max_tool_calls_per_turn` telemetry calls in one turn; further calls in that turn are cancelled
    (they run nothing and do not use the request budget) and the agent is told to hand off. The request itself goes on.
    Per request: every other tool call counts toward `max_tool_calls`; beyond it the investigation stops (`max_tool_calls`).
    Planner: it may hand work back to a specialist `max_planner_handoffs` times; a further handoff is cancelled and the planner is
    told to submit with what it has (or root_cause=null). This keeps the run inside max_handoffs.
    """

    def __init__(self, ctx: IncidentContext) -> None:
        self._ctx = ctx
        self._turn_calls: dict[str, int] = {}
        self._planner_handoffs = 0

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeInvocationEvent, self._new_turn)
        registry.add_callback(BeforeToolCallEvent, self._before_tool)

    def _new_turn(self, event: BeforeInvocationEvent) -> None:
        with self._ctx.lock:
            self._turn_calls[getattr(event.agent, "name", "unknown")] = 0

    def _over_turn_cap(self, agent: str) -> bool:
        per_turn = self._ctx.settings.limits.max_tool_calls_per_turn
        with self._ctx.lock:
            used = self._turn_calls.get(agent, 0)
            if per_turn and used >= per_turn:
                return True
            self._turn_calls[agent] = used + 1
            return False

    def _before_tool(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name == "handoff_to_agent":
            if getattr(event.agent, "name", "") == PLANNER:
                with self._ctx.lock:
                    self._planner_handoffs += 1
                    over = self._planner_handoffs > self._ctx.settings.limits.max_planner_handoffs
                if over:
                    event.cancel_tool = (
                        "You already sent the investigation back to a specialist. Do not hand off again: call submit_report now "
                        "with the evidence you have, or with root_cause=null and no proposal if the cause is not established."
                    )
            return
        if self._ctx.limit_hit == TOKEN_LIMIT:
            event.cancel_tool = "Token budget reached. Stop investigating and finish."
            return
        if name in TELEMETRY_TOOLS and self._over_turn_cap(getattr(event.agent, "name", "unknown")):
            per_turn = self._ctx.settings.limits.max_tool_calls_per_turn
            event.cancel_tool = f"Only {per_turn} tool calls per turn. Call no more tools now: hand off with what you found."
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
