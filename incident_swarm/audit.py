"""Append-only audit log and the hook that feeds it (R7.2, R7.3).

Tool calls and handoffs are written by `AuditHook`, never by the model. Proposal and
approval records are written by the approval service. Raw log, metric or deployment
contents are never written: only tool names, validated arguments, ids and counts.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strands.hooks import AfterToolCallEvent, HookProvider, HookRegistry

from .events import EventSink

DEFAULT_REASON_CHARS = 200
_SAFE_ARG_TOOLS = {"search_logs", "get_metric", "list_deployments", "get_topology"}


class AuditLog:
    """Thread-safe JSON-lines writer. Opened in append mode only."""

    def __init__(self, path: Path, mirror_stdout: bool = False) -> None:
        self.path = Path(path)
        self._mirror = mirror_stdout  # on AgentCore, stdout reaches CloudWatch Logs; the local file is lost with the session
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record(self, type_: str, **fields: Any) -> dict[str, Any]:
        entry = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds"), "type": type_, **fields}
        line = json.dumps(entry, default=str, separators=(",", ":"))
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            if self._mirror:
                print(line, file=sys.stdout, flush=True)  # plain JSON, so CloudWatch metric filters can read the fields
        return entry

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]


class AuditHook(HookProvider):
    """Writes one audit line per tool call and per handoff, and emits matching stream events."""

    def __init__(
        self, audit: AuditLog, sink: EventSink, request_id: str, incident_id: str, reason_chars: int = DEFAULT_REASON_CHARS
    ) -> None:
        self._audit = audit
        self._reason_chars = reason_chars
        self._sink = sink
        self._ids = {"request_id": request_id, "incident_id": incident_id}

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(AfterToolCallEvent, self._after_tool)

    def _after_tool(self, event: AfterToolCallEvent) -> None:
        name = event.tool_use["name"]
        agent = getattr(event.agent, "name", "unknown")
        tool_input = event.tool_use.get("input") or {}
        status = event.result.get("status", "unknown") if isinstance(event.result, dict) else "unknown"
        cancelled = event.cancel_message is not None
        duration_ms = int((event.duration or 0.0) * 1000)

        if name == "handoff_to_agent":
            reason = str(tool_input.get("message", ""))[: self._reason_chars]
            target = str(tool_input.get("agent_name", ""))
            # The reason is model text that may quote telemetry, so the audit keeps only its length (R7.2).
            self._audit.record(
                "handoff",
                **self._ids,
                tool_use_id=event.tool_use["toolUseId"],
                from_agent=agent,
                to_agent=target,
                reason_chars=len(reason),
                status=status,
                cancelled=cancelled,
            )
            if status == "success" and not cancelled:
                self._sink.emit("handoff", **{"from": agent, "to": target, "reason": reason})
            return

        args = dict(tool_input) if name in _SAFE_ARG_TOOLS else {}
        self._audit.record(
            "tool_call",
            **self._ids,
            tool_use_id=event.tool_use["toolUseId"],
            tool=name,
            agent=agent,
            args=args,
            status=status,
            cancelled=cancelled,
            duration_ms=duration_ms,
        )
        self._sink.emit("tool", name=name, agent=agent, duration_ms=duration_ms, status=status, cancelled=cancelled)
