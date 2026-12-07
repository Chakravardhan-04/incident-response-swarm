"""R4 + R8: proposal state machine, parameter rules, approver role, idempotent execution."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from incident_swarm.audit import AuditLog
from incident_swarm.authz import AllowlistAuthenticator, Identity
from incident_swarm.config import ProposalPolicy
from incident_swarm.proposals import ApprovalService, InMemoryProposalStore, ProposalRejected
from incident_swarm.report import ProposalSpec

DEPLOYMENTS = frozenset({"D-1"})
SERVICES = frozenset({"checkout", "payments"})
APPROVER = Identity("alice", frozenset({"approver"}))
USER = Identity("bob")


class Clock:
    def __init__(self):
        self.now = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def svc(tmp_path, clock):
    return ApprovalService(ProposalPolicy(), InMemoryProposalStore(), AuditLog(tmp_path / "a.jsonl"), clock)


def spec(action="rollback_deployment", target="D-1", parameters=None):
    return ProposalSpec(action=action, target=target, parameters=parameters or {}, evidence_ids=["list_deployments:D-1"], risk="low")


def create(svc, s=None, incident="I-1"):
    return svc.create(s or spec(), incident, "bob", "R-1", DEPLOYMENTS, SERVICES)


def test_proposal_is_stored_pending_with_actor_and_15_minute_expiry(svc, clock):
    p = create(svc)
    assert p.status == "pending" and p.actor_id == "bob" and p.incident_id == "I-1"
    assert p.expires_at - p.created_at == timedelta(minutes=15)


def test_approve_executes_once(svc):
    p = create(svc)
    res = svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R-2")
    assert res.ok and res.status == "executed" and res.action_result["simulated"]
    assert len(svc.executions) == 1


def test_second_approval_is_rejected_as_used(svc):
    p = create(svc)
    svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R-2")
    again = svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R-3")
    assert not again.ok and again.reason == "already_used" and len(svc.executions) == 1


def test_concurrent_approvals_execute_exactly_once(svc):
    p = create(svc)
    results = []
    barrier = threading.Barrier(8)

    def go():
        barrier.wait()
        results.append(svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R"))

    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(r.ok for r in results) == 1 and len(svc.executions) == 1


def test_expired_proposal_is_rejected(svc, clock):
    p = create(svc)
    clock.now += timedelta(minutes=15, seconds=1)
    res = svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R")
    assert not res.ok and res.reason == "expired" and svc.executions == []


def test_unknown_proposal_is_rejected(svc):
    assert svc.approve(APPROVER, "I-1", "P-nope", "approve", "R").reason == "unknown_proposal"


def test_proposal_from_another_incident_is_rejected(svc):
    p = create(svc, incident="I-1")
    res = svc.approve(APPROVER, "I-2", p.proposal_id, "approve", "R")
    assert not res.ok and res.reason == "wrong_incident" and svc.executions == []


def test_non_approver_is_rejected_and_cannot_probe_state(svc):
    p = create(svc)
    res = svc.approve(USER, "I-1", p.proposal_id, "approve", "R")
    assert not res.ok and res.reason == "not_authorised"
    assert svc.approve(USER, "I-1", "P-nope", "approve", "R").reason == "not_authorised"  # same answer, nothing leaked
    assert svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R").ok  # still pending afterwards


def test_reject_decision_denies_and_cannot_be_reused(svc):
    p = create(svc)
    res = svc.approve(APPROVER, "I-1", p.proposal_id, "reject", "R")
    assert res.ok and res.status == "denied" and svc.executions == []
    assert svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R").reason == "already_used"


def test_bad_decision_value_is_rejected(svc):
    p = create(svc)
    assert not svc.approve(APPROVER, "I-1", p.proposal_id, "yes please", "R").ok


def test_rollback_target_must_come_from_list_deployments(svc):
    with pytest.raises(ProposalRejected, match="not returned by list_deployments"):
        create(svc, spec(target="D-999"))
    with pytest.raises(ProposalRejected):
        create(svc, spec(target="api-gateway"))


@pytest.mark.parametrize("replicas,ok", [(1, True), (10, True), (0, False), (11, False), ("5", False), (True, False), (None, False)])
def test_scale_stays_within_min_and_max(svc, replicas, ok):
    s = spec("scale_service", "checkout", {"replicas": replicas})
    if ok:
        create(svc, s)
    else:
        with pytest.raises(ProposalRejected):
            create(svc, s)


def test_scale_rejects_unknown_parameters_and_unknown_service(svc):
    with pytest.raises(ProposalRejected):
        create(svc, spec("scale_service", "checkout", {"replicas": 3, "force": True}))
    with pytest.raises(ProposalRejected, match="unknown service"):
        create(svc, spec("scale_service", "billing", {"replicas": 3}))


def test_restart_is_allowed_once_per_service_per_incident(svc):
    p1 = create(svc, spec("restart_service", "checkout"))
    assert svc.approve(APPROVER, "I-1", p1.proposal_id, "approve", "R").ok
    with pytest.raises(ProposalRejected, match="already restarted"):
        create(svc, spec("restart_service", "checkout"))
    create(svc, spec("restart_service", "payments"))  # another service is fine
    create(svc, spec("restart_service", "checkout"), incident="I-2")  # another incident is fine


def test_restart_rule_is_checked_again_at_approval(svc):
    a = create(svc, spec("restart_service", "checkout"))
    b = create(svc, spec("restart_service", "checkout"))  # both pending before either ran
    assert svc.approve(APPROVER, "I-1", a.proposal_id, "approve", "R").ok
    res = svc.approve(APPROVER, "I-1", b.proposal_id, "approve", "R")
    assert not res.ok and "already restarted" in res.reason and len(svc.executions) == 1


def test_stored_proposal_is_revalidated_at_approval(tmp_path, clock):
    store = InMemoryProposalStore()
    audit = AuditLog(tmp_path / "a.jsonl")
    wide = ApprovalService(ProposalPolicy(scale_max=10), store, audit, clock)
    p = wide.create(spec("scale_service", "checkout", {"replicas": 8}), "I-1", "bob", "R", DEPLOYMENTS, SERVICES)
    strict = ApprovalService(ProposalPolicy(scale_max=5), store, audit, clock)  # policy tightened afterwards
    res = strict.approve(APPROVER, "I-1", p.proposal_id, "approve", "R")
    assert not res.ok and res.reason.startswith("invalid_proposal") and strict.executions == []


def test_audit_log_records_proposal_and_every_decision(svc):
    p = create(svc)
    svc.approve(USER, "I-1", p.proposal_id, "approve", "R-a")
    svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R-b")
    svc.approve(APPROVER, "I-1", p.proposal_id, "approve", "R-c")
    lines = svc._audit.read()
    assert [l["type"] for l in lines] == ["proposal", "approval", "approval", "approval"]
    assert [l["outcome"] for l in lines[1:]] == ["rejected", "executed", "rejected"]
    assert all(l["proposal_id"] == p.proposal_id and "ts" in l for l in lines)


def test_authenticator_assigns_the_approver_role_outside_the_model():
    auth = AllowlistAuthenticator({"alice"})
    assert "approver" in auth.authenticate("alice").roles
    assert auth.authenticate("bob").roles == frozenset()
