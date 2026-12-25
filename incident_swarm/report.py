"""Report schema and verification (R3).

The planner submits a `ReportSubmission` through the `submit_report` tool. The code, not
the model, decides the final `status` and checks every evidence reference against the
registry of the current request.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .evidence import EvidenceRegistry

Action = Literal["rollback_deployment", "restart_service", "scale_service"]
Status = Literal["complete", "incomplete", "unverified"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProposalSpec(_Strict):
    action: Action
    target: str = Field(min_length=1, max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(min_length=1, max_length=20)
    risk: Literal["low", "medium", "high"]


class TimelineEntry(_Strict):
    ts: str = Field(max_length=40)
    event: str = Field(max_length=300)


class Hypothesis(_Strict):
    text: str = Field(max_length=300)
    confidence: float = Field(ge=0, le=1)


class ReportSubmission(_Strict):
    """What the model may supply. It cannot set status or resolution results."""

    summary: str = Field(min_length=1, max_length=1000)
    timeline: list[TimelineEntry] = Field(default_factory=list, max_length=20)
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=5)
    root_cause: str | None = Field(default=None, max_length=500)
    evidence_ids: list[str] = Field(default_factory=list, max_length=40)
    proposal: ProposalSpec | None = None
    justification: str | None = Field(default=None, max_length=500)


class Report(ReportSubmission):
    status: Status
    unresolved_refs: list[str] = Field(default_factory=list)
    proposal_id: str | None = None
    notes: list[str] = Field(default_factory=list)


class SubmitResult(BaseModel):
    accepted: bool
    message: str
    report: Report | None = None


class ReportCollector:
    """Receives the planner's report for ONE request and applies rules R3.2 and R4.3.

    submit() only validates and records in memory, so the tool has no external side effect."""

    def __init__(
        self,
        registry: EvidenceRegistry,
        validate_proposal: Callable[[ProposalSpec], None],
    ) -> None:
        self._registry = registry
        self._validate = validate_proposal
        self._regenerations = 0
        self.report: Report | None = None

    def submit(self, raw: dict[str, Any]) -> SubmitResult:
        if self.report is not None:
            return SubmitResult(accepted=False, message="a report was already accepted for this incident")
        try:
            sub = ReportSubmission.model_validate(raw)
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
            return SubmitResult(accepted=False, message=f"report does not match the schema: {problems}")

        sub.hypotheses.sort(key=lambda h: h.confidence, reverse=True)
        refs = list(dict.fromkeys(sub.evidence_ids + (sub.proposal.evidence_ids if sub.proposal else [])))
        unresolved = self._registry.unresolved(refs)

        if sub.root_cause is None and sub.proposal is not None:
            return SubmitResult(
                accepted=False, message="a proposal needs a root cause; submit root_cause=null without a proposal if the cause is unknown"
            )

        if unresolved and self._regenerations == 0:
            self._regenerations = 1
            return SubmitResult(
                accepted=False,
                message=f"rejected: these evidence ids were never returned by a tool in this investigation: {unresolved}. "
                "Remove exactly these ids and submit again, citing only ids a tool printed. A query that found nothing has no id; "
                "this is the last chance before the report is marked unverified.",
            )

        if unresolved:
            self.report = Report(
                **sub.model_dump(exclude={"proposal"}),
                proposal=None,
                status="unverified",
                unresolved_refs=unresolved,
                notes=["evidence references could not be verified; no proposal is stored"],
            )
            return SubmitResult(accepted=True, message="report accepted as unverified", report=self.report)

        if sub.root_cause is None:
            self.report = Report(**sub.model_dump(), status="incomplete", notes=["no root cause established"])
            return SubmitResult(accepted=True, message="report accepted as incomplete", report=self.report)

        if sub.proposal is None:
            # A cause the planner would not act on is not treated as established (scenario D). This only ever downgrades a report.
            self.report = Report(
                **sub.model_dump(exclude={"root_cause"}),
                root_cause=None,
                status="incomplete",
                notes=["no action was proposed, so the candidate cause is not treated as established (see hypotheses)"],
            )
            return SubmitResult(accepted=True, message="report accepted as incomplete: a root cause needs a proposal", report=self.report)

        try:
            self._validate(sub.proposal)
        except ValueError as exc:
            return SubmitResult(accepted=False, message=f"proposal rejected: {exc}")

        self.report = Report(**sub.model_dump(), status="complete")
        return SubmitResult(accepted=True, message="report accepted", report=self.report)

    def finalize(self, create_proposal: Callable[[ProposalSpec], str]) -> None:
        """Called by service code after the swarm ends. The model has no tool that stores a proposal."""
        if self.report and self.report.status == "complete" and self.report.proposal is not None:
            self.report.proposal_id = create_proposal(self.report.proposal)
