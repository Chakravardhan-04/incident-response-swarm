"""Runtime configuration: every limit, bound and policy number lives here, and the agent prompts are built from it.

Model id and region come from the environment (never from code). Defaults for limits
follow requirements R6. Fixed protocol details (tool names, evidence sources, event types)
stay next to the code that defines them.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_secret(secret_id: str) -> str:
    """Read a secret string from AWS Secrets Manager, in the runtime's own region."""
    import boto3

    region = os.environ.get("INCIDENT_REGION") or os.environ.get("AWS_REGION")
    value = boto3.client("secretsmanager", region_name=region).get_secret_value(SecretId=secret_id)["SecretString"]
    return str(value).strip()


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
    max_total_tokens: int = 150_000  # per request, all agents together; the worst measured run used about 116k (docs/cost-estimate.md)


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
    agent_model_ids: dict[str, str] = field(default_factory=dict)  # optional per-agent model id (INCIDENT_MODEL_ID_<AGENT>)
    prompt_cache: bool = False  # Bedrock prompt caching (INCIDENT_PROMPT_CACHE=1)
    price_input_per_mtok: float = 1.0  # USD per million tokens, only used for the cost estimate in the audit log
    price_output_per_mtok: float = 5.0
    release_id: str = "local"  # set by scripts/deploy.sh (INCIDENT_RELEASE_ID); names the artifact in S3, used for rollback
    git_sha: str = "unknown"  # INCIDENT_GIT_SHA
    approver_key_secret_id: str | None = None  # Secrets Manager secret holding the approver key (INCIDENT_APPROVER_KEY_SECRET_ID)

    @classmethod
    def from_env(cls, secret_loader: Callable[[str], str] = load_secret) -> Settings:
        """Read the settings from the environment. The approver key comes from Secrets Manager when a secret id is given,
        so it never has to sit in the runtime's environment variables (decision D19)."""
        secret_id = os.environ.get("INCIDENT_APPROVER_KEY_SECRET_ID") or None
        approver_key = os.environ.get("INCIDENT_APPROVER_KEY") or None
        if approver_key is None and secret_id:
            approver_key = secret_loader(secret_id) or None
        approvers = frozenset(a.strip() for a in os.environ.get("INCIDENT_APPROVERS", "").split(",") if a.strip())
        limits = Limits(
            node_timeout_s=float(os.environ.get("INCIDENT_NODE_TIMEOUT_S", Limits.node_timeout_s)),
            execution_timeout_s=float(os.environ.get("INCIDENT_EXECUTION_TIMEOUT_S", Limits.execution_timeout_s)),
            max_total_tokens=int(os.environ.get("INCIDENT_MAX_TOTAL_TOKENS", Limits.max_total_tokens)),
        )
        prefix = "INCIDENT_MODEL_ID_"
        agent_models = {k[len(prefix) :].lower(): v for k, v in os.environ.items() if k.startswith(prefix) and v}
        return cls(
            limits=limits,
            bedrock_max_attempts=int(os.environ.get("INCIDENT_BEDROCK_MAX_ATTEMPTS", cls.bedrock_max_attempts)),
            audit_path=Path(os.environ.get("INCIDENT_AUDIT_PATH", str(ROOT / "audit" / "audit.jsonl"))),
            model_id=os.environ.get("INCIDENT_MODEL_ID"),
            region=os.environ.get("INCIDENT_REGION"),
            approvers=approvers,
            approver_key=approver_key,
            approver_key_secret_id=secret_id,
            release_id=os.environ.get("INCIDENT_RELEASE_ID", cls.release_id),
            git_sha=os.environ.get("INCIDENT_GIT_SHA", cls.git_sha),
            require_signed_approvals=os.environ.get("INCIDENT_REQUIRE_SIGNED_APPROVALS", "") == "1",
            audit_stdout=os.environ.get("INCIDENT_AUDIT_STDOUT", "") == "1",
            agent_model_ids=agent_models,
            prompt_cache=os.environ.get("INCIDENT_PROMPT_CACHE", "") == "1",
            price_input_per_mtok=float(os.environ.get("INCIDENT_PRICE_INPUT_PER_MTOK", cls.price_input_per_mtok)),
            price_output_per_mtok=float(os.environ.get("INCIDENT_PRICE_OUTPUT_PER_MTOK", cls.price_output_per_mtok)),
        )
