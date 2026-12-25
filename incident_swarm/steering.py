"""Steering for the remediation planner (R5).

R5.1: a root cause must be supported by at least two different evidence sources.
R5.2: a proposal may only target a service that appears in the evidence, unless the
      planner gives a justification.
Signal: a root cause must cite at least one hard sign of a change (an ERROR log line or a deployment in the 24 hours before the
      alarm). Warnings and metrics alone never establish a cause (scenario D: no invented root cause).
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
            unknown = self._registry.unresolved(cited)
            fix_ids = (
                f"These cited ids were never returned by a tool, so they count for nothing: {unknown[:5]}. "
                "Quote each id exactly as the tool printed it, with the tool name before the colon, for example "
                "get_metric:M-inventory-cpu_percent-030. Fix the ids and submit again before you ask for more evidence. "
                if unknown
                else ""
            )
            return Guide(
                reason=f"The root cause is supported by {len(sources)} evidence source(s) ({sorted(sources) or 'none'}). "
                f"At least {self._min_sources} different sources (logs, metrics, deployments) are required. {fix_ids}"
                "If a kind of evidence is really missing, hand off to the specialist who can get it, then submit again, "
                "or submit root_cause=null if the cause cannot be established."
            )

        if not self._registry.has_signal(cited):
            return Guide(
                reason="No cited evidence shows a change. A root cause needs at least one ERROR log line or a deployment from the "
                "24 hours before the alarm; warnings and metrics alone are background noise. Cite the error lines or the recent "
                "deployment you were given, or, if there are none, submit root_cause=null and no proposal now."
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
