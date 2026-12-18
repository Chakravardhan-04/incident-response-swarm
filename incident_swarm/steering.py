"""Steering for the remediation planner (R5).

R5.1: a root cause must be supported by at least two different evidence sources.
R5.2: a proposal may only target a service that appears in the evidence, unless the
      planner gives a justification.
R5.3: fail closed. The stock SteeringHandler swallows exceptions from steer_before_tool
      and lets the call through. We catch every error ourselves and block instead.
"""

from __future__ import annotations

import logging
from typing import Any

from strands.types.tools import ToolUse
from strands.vended_plugins.steering import Guide, Proceed, SteeringHandler, ToolSteeringAction

from .config import ProposalPolicy
from .evidence import EvidenceRegistry

logger = logging.getLogger(__name__)


class PlannerSteering(SteeringHandler):
    name = "planner_steering"

    def __init__(self, registry: EvidenceRegistry, min_sources: int = ProposalPolicy.min_evidence_sources) -> None:
        super().__init__()
        self._registry = registry
        self._min_sources = min_sources

    async def steer_before_tool(self, *, agent: Any, tool_use: ToolUse, **kwargs: Any) -> ToolSteeringAction:
        try:
            return self._evaluate(tool_use)
        except Exception:  # fail closed: any internal error blocks the call
            logger.exception("steering evaluation failed; blocking the tool call")
            return Guide(reason="The policy check failed internally, so this call is blocked.")

    def _evaluate(self, tool_use: ToolUse) -> ToolSteeringAction:
        if tool_use["name"] != "submit_report":
            return Proceed(reason="not the report tool")
        report = tool_use["input"]["report"]
        if report.get("root_cause") is None:
            return Proceed(reason="no root cause is claimed")

        cited = list(report.get("evidence_ids", []))
        proposal = report.get("proposal")
        if proposal:
            cited += list(proposal.get("evidence_ids", []))
        sources = self._registry.sources(cited)
        if len(sources) < self._min_sources:
            return Guide(
                reason=f"The root cause is supported by {len(sources)} evidence source(s) ({sorted(sources) or 'none'}). "
                f"At least {self._min_sources} different sources (logs, metrics, deployments) are required. "
                "Hand off to a specialist to gather the missing kind of evidence, then submit again, "
                "or submit root_cause=null if the cause cannot be established."
            )

        if proposal and not report.get("justification"):
            service = self._target_service(proposal)
            if service not in self._registry.services():
                return Guide(
                    reason=f"The proposal targets '{proposal['target']}', which no evidence mentions. "
                    "Choose a target that appears in the evidence, or explain it in the 'justification' field."
                )
        return Proceed(reason="evidence is sufficient")

    def _target_service(self, proposal: dict[str, Any]) -> str | None:
        if proposal["action"] == "rollback_deployment":
            for item in self._registry.ids():
                ev = self._registry.get(item)
                if ev and ev.source == "deployments" and ev.ref == proposal["target"]:
                    return ev.service
            return None
        return str(proposal["target"])
