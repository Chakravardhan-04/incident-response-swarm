"""Proposal store and the approval service (R4).

The swarm can only create a `pending` proposal. `ApprovalService.approve` is a separate
operation, called by an authorised human through the entrypoint. It re-validates the
proposal against policy and executes (simulates) the action at most once.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .audit import AuditLog
from .authz import Identity, is_approver
from .config import ProposalPolicy
from .report import ProposalSpec


class ProposalRejected(ValueError):
    """Raised for rule violations. The message is safe to show to callers and to the model."""


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    incident_id: str
    actor_id: str
    action: str
    target: str
    parameters: dict[str, Any]
    evidence_ids: tuple[str, ...]
    risk: str
    status: str  # pending | executed | denied
    created_at: datetime
    expires_at: datetime
    listed_deployments: frozenset[str] = field(default_factory=frozenset)
    known_services: frozenset[str] = field(default_factory=frozenset)


class ProposalStore(Protocol):
    """Swap point for persistence when investigate and approve run in different sessions."""

    lock: threading.RLock

    def put(self, proposal: Proposal) -> None: ...
    def get(self, proposal_id: str) -> Proposal | None: ...
    def update(self, proposal: Proposal) -> None: ...
    def restarted(self, incident_id: str, service: str) -> bool: ...
    def mark_restarted(self, incident_id: str, service: str) -> None: ...


class InMemoryProposalStore:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self._items: dict[str, Proposal] = {}
        self._restarts: set[tuple[str, str]] = set()

    def put(self, proposal: Proposal) -> None:
        self._items[proposal.proposal_id] = proposal

    def get(self, proposal_id: str) -> Proposal | None:
        return self._items.get(proposal_id)

    def update(self, proposal: Proposal) -> None:
        self._items[proposal.proposal_id] = proposal

    def restarted(self, incident_id: str, service: str) -> bool:
        return (incident_id, service) in self._restarts

    def mark_restarted(self, incident_id: str, service: str) -> None:
        self._restarts.add((incident_id, service))


@dataclass(frozen=True)
class ApprovalResult:
    ok: bool
    status: str
    reason: str | None = None
    proposal_id: str | None = None
    action_result: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


def validate_action(
    spec_action: str,
    target: str,
    parameters: dict[str, Any],
    *,
    listed_deployments: frozenset[str],
    known_services: frozenset[str],
    policy: ProposalPolicy,
) -> None:
    """Rules R4.3. Used when a proposal is created and again when it is approved."""
    if spec_action == "rollback_deployment":
        if parameters:
            raise ProposalRejected("rollback_deployment takes no parameters")
        if target not in listed_deployments:
            raise ProposalRejected(f"deployment '{target}' was not returned by list_deployments in this incident")
    elif spec_action == "scale_service":
        if target not in known_services:
            raise ProposalRejected(f"unknown service '{target}'")
        replicas = parameters.get("replicas")
        if set(parameters) != {"replicas"} or isinstance(replicas, bool) or not isinstance(replicas, int):
            raise ProposalRejected("scale_service needs exactly one integer parameter: replicas")
        if not policy.scale_min <= replicas <= policy.scale_max:
            raise ProposalRejected(f"replicas must be between {policy.scale_min} and {policy.scale_max}")
    elif spec_action == "restart_service":
        if parameters:
            raise ProposalRejected("restart_service takes no parameters")
        if target not in known_services:
            raise ProposalRejected(f"unknown service '{target}'")
    else:
        raise ProposalRejected(f"unknown action '{spec_action}'")


class ApprovalService:
    def __init__(
        self,
        policy: ProposalPolicy,
        store: ProposalStore,
        audit: AuditLog,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._policy = policy
        self._store = store
        self._audit = audit
        self._clock = clock
        self.executions: list[dict[str, Any]] = []

    # ---- phase 1: proposal (called by code after the report is accepted) ----
    def validate(self, spec: ProposalSpec, incident_id: str, listed_deployments: frozenset[str], known_services: frozenset[str]) -> None:
        validate_action(
            spec.action,
            spec.target,
            spec.parameters,
            listed_deployments=listed_deployments,
            known_services=known_services,
            policy=self._policy,
        )
        if spec.action == "restart_service" and self._store.restarted(incident_id, spec.target):
            raise ProposalRejected(f"service '{spec.target}' was already restarted in this incident")

    def create(
        self,
        spec: ProposalSpec,
        incident_id: str,
        actor_id: str,
        request_id: str,
        listed_deployments: frozenset[str],
        known_services: frozenset[str],
    ) -> Proposal:
        self.validate(spec, incident_id, listed_deployments, known_services)
        now = self._clock()
        proposal = Proposal(
            proposal_id=f"P-{uuid.uuid4().hex[:12]}",
            incident_id=incident_id,
            actor_id=actor_id,
            action=spec.action,
            target=spec.target,
            parameters=dict(spec.parameters),
            evidence_ids=tuple(spec.evidence_ids),
            risk=spec.risk,
            status="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=self._policy.ttl_seconds),
            listed_deployments=listed_deployments,
            known_services=known_services,
        )
        with self._store.lock:
            self._store.put(proposal)
        self._audit.record(
            "proposal",
            request_id=request_id,
            incident_id=incident_id,
            proposal_id=proposal.proposal_id,
            actor_id=actor_id,
            action=spec.action,
            target=spec.target,
            risk=spec.risk,
            expires_at=proposal.expires_at.isoformat(),
        )
        return proposal

    # ---- phase 2: approval (separate call, authorised human) ----
    def approve(self, identity: Identity, incident_id: str, proposal_id: str, decision: str, request_id: str) -> ApprovalResult:
        def done(result: ApprovalResult) -> ApprovalResult:
            self._audit.record(
                "approval",
                request_id=request_id,
                incident_id=incident_id,
                proposal_id=proposal_id,
                actor_id=identity.actor_id,
                decision=decision,
                outcome=result.status,
                reason=result.reason,
            )
            return result

        if decision not in ("approve", "reject"):
            return done(ApprovalResult(False, "rejected", "decision must be 'approve' or 'reject'", proposal_id))
        if not is_approver(identity):
            return done(ApprovalResult(False, "rejected", "not_authorised", proposal_id))

        with self._store.lock:
            proposal = self._store.get(proposal_id)
            if proposal is None:
                return done(ApprovalResult(False, "rejected", "unknown_proposal", proposal_id))
            if proposal.incident_id != incident_id:
                return done(ApprovalResult(False, "rejected", "wrong_incident", proposal_id))
            if proposal.status != "pending":
                return done(ApprovalResult(False, "rejected", "already_used", proposal_id))
            if self._clock() >= proposal.expires_at:
                return done(ApprovalResult(False, "rejected", "expired", proposal_id))

            if decision == "reject":
                self._store.update(replace(proposal, status="denied"))
                return done(ApprovalResult(True, "denied", None, proposal_id))

            try:  # never trust the stored proposal blindly
                validate_action(
                    proposal.action,
                    proposal.target,
                    proposal.parameters,
                    listed_deployments=proposal.listed_deployments,
                    known_services=proposal.known_services,
                    policy=self._policy,
                )
                if proposal.action == "restart_service" and self._store.restarted(incident_id, proposal.target):
                    raise ProposalRejected(f"service '{proposal.target}' was already restarted in this incident")
            except ProposalRejected as exc:
                return done(ApprovalResult(False, "rejected", f"invalid_proposal: {exc}", proposal_id))

            self._store.update(replace(proposal, status="executed"))
            if proposal.action == "restart_service":
                self._store.mark_restarted(incident_id, proposal.target)
            result = {
                "action": proposal.action,
                "target": proposal.target,
                "parameters": proposal.parameters,
                "simulated": True,
                "executed_at": self._clock().isoformat(),
            }
            self.executions.append(result)
            return done(ApprovalResult(True, "executed", None, proposal_id, result))
