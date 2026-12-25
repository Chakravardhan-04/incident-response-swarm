"""Rule-based hint for runs that end without a report (timeout, throttling, a limit). No model involved.

The hint names the most recent deployment on the alarmed service or its direct dependencies in the
24 hours before the alarm. It is a lead for the on-call person, never evidence: it carries no
evidence id, creates no proposal, and only short fixture fields are copied (no free text).
"""

from __future__ import annotations

from typing import Any

from .evidence import RECENT_DEPLOYMENT
from .scenario import Scenario, parse_ts

WINDOW = RECENT_DEPLOYMENT
_FIELD_CHARS = 64


def _short(value: Any) -> str:
    return "".join(c for c in str(value) if c.isprintable() and c not in "<>")[:_FIELD_CHARS]


def rule_based_hint(scenario: Scenario, service: str) -> dict[str, Any] | None:
    deps = scenario.topology["services"].get(service, {}).get("depends_on", [])
    near = {service, *deps}
    candidates = [
        d for d in scenario.deployments if d.get("service") in near and scenario.now - WINDOW <= parse_ts(d["ts"]) <= scenario.now
    ]
    if not candidates:
        return None
    latest = max(candidates, key=lambda d: parse_ts(d["ts"]))
    return {
        "kind": "rule_based_hint",
        "verified": False,
        "note": "No model result. The latest recent deployment near the alarmed service. A lead to check, not a finding.",
        "deployment": _short(latest["id"]),
        "service": _short(latest["service"]),
        "version": _short(latest["version"]),
        "deployed_at": _short(latest["ts"]),
    }
