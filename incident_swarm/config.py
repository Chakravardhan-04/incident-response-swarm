"""Runtime configuration: every limit, bound and policy number lives here, and the agent prompts are built from it.

Model id and region come from the environment (never from code). Defaults for limits
follow requirements R6. Fixed protocol details (tool names, evidence sources, event types)
stay next to the code that defines them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Limits:
    max_handoffs: int = 8
    max_iterations: int = 12
    ping_pong_window: int = 6
    ping_pong_min_unique: int = 3
    execution_timeout_s: float = 90.0
    node_timeout_s: float = 30.0
    max_tool_calls: int = 20
    tool_calls_per_turn_hint: int = 4  # prompt guidance for one agent turn; the enforced cap is max_tool_calls
    max_description_chars: int = 8000
    handoff_reason_chars: int = 200  # handoff reason length streamed to callers (the audit log keeps only its length)


@dataclass(frozen=True)
class ToolBounds:
    max_log_lines: int = 20
    max_metric_points: int = 30
    max_deployments: int = 10
    max_line_chars: int = 300
    max_output_chars: int = 4000
    max_query_chars: int = 80
    max_minutes: int = 1440
    max_hours: int = 168


@dataclass(frozen=True)
class ProposalPolicy:
    ttl_seconds: int = 15 * 60
    scale_min: int = 1
    scale_max: int = 10
    min_evidence_sources: int = 2  # different sources (logs, metrics, deployments) a root cause needs (R5.1)


@dataclass(frozen=True)
class Settings:
    limits: Limits = field(default_factory=Limits)
    bounds: ToolBounds = field(default_factory=ToolBounds)
    policy: ProposalPolicy = field(default_factory=ProposalPolicy)
    scenarios_dir: Path = ROOT / "scenarios"
    audit_path: Path = ROOT / "audit" / "audit.jsonl"
    model_id: str | None = None
    region: str | None = None
    approvers: frozenset[str] = frozenset()
    bedrock_max_attempts: int = 8
    approver_key: str | None = None
    require_signed_approvals: bool = False  # deployed runtimes set this: refuse to start without an approver key
    audit_stdout: bool = False

    @classmethod
    def from_env(cls) -> Settings:
        approvers = frozenset(a.strip() for a in os.environ.get("INCIDENT_APPROVERS", "").split(",") if a.strip())
        limits = Limits(
            node_timeout_s=float(os.environ.get("INCIDENT_NODE_TIMEOUT_S", Limits.node_timeout_s)),
            execution_timeout_s=float(os.environ.get("INCIDENT_EXECUTION_TIMEOUT_S", Limits.execution_timeout_s)),
        )
        return cls(
            limits=limits,
            bedrock_max_attempts=int(os.environ.get("INCIDENT_BEDROCK_MAX_ATTEMPTS", cls.bedrock_max_attempts)),
            audit_path=Path(os.environ.get("INCIDENT_AUDIT_PATH", str(ROOT / "audit" / "audit.jsonl"))),
            model_id=os.environ.get("INCIDENT_MODEL_ID"),
            region=os.environ.get("INCIDENT_REGION"),
            approvers=approvers,
            approver_key=os.environ.get("INCIDENT_APPROVER_KEY") or None,
            require_signed_approvals=os.environ.get("INCIDENT_REQUIRE_SIGNED_APPROVALS", "") == "1",
            audit_stdout=os.environ.get("INCIDENT_AUDIT_STDOUT", "") == "1",
        )
