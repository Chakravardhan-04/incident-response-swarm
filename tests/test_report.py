"""R3: schema, evidence verification, one regeneration, then 'unverified'."""

from __future__ import annotations

from incident_swarm.evidence import EvidenceRegistry
from incident_swarm.proposals import ProposalRejected
from incident_swarm.report import ReportCollector

from conftest import report_payload


def registry() -> EvidenceRegistry:
    reg = EvidenceRegistry()
    reg.add("search_logs", "checkout", "L-1", "ERROR boom")
    reg.add("list_deployments", "checkout", "D-1", "deploy 1.0")
    return reg


def collector(reg=None, validate=lambda spec: None) -> ReportCollector:
    return ReportCollector(reg or registry(), validate)


def test_valid_report_is_complete():
    c = collector()
    proposal = {"action": "rollback_deployment", "target": "D-1", "parameters": {}, "evidence_ids": ["list_deployments:D-1"], "risk": "low"}
    res = c.submit(report_payload(evidence_ids=["search_logs:L-1", "list_deployments:D-1"], proposal=proposal)["report"])
    assert res.accepted and c.report.status == "complete" and c.report.unresolved_refs == []


def test_a_root_cause_without_a_proposal_is_not_treated_as_established():
    c = collector()
    res = c.submit(report_payload(root_cause="probably inventory", evidence_ids=["search_logs:L-1", "list_deployments:D-1"])["report"])
    assert res.accepted and c.report.status == "incomplete" and c.report.root_cause is None and c.report.proposal is None
    assert "not treated as established" in c.report.notes[0]


def test_unresolved_reference_is_rejected_once_then_flagged_unverified():
    c = collector()
    body = report_payload(evidence_ids=["search_logs:L-1", "search_logs:L-999"])["report"]
    first = c.submit(body)
    assert not first.accepted and "search_logs:L-999" in first.message and c.report is None
    second = c.submit(body)
    assert second.accepted and c.report.status == "unverified" and c.report.unresolved_refs == ["search_logs:L-999"]


def test_unresolved_reference_inside_the_proposal_is_also_checked():
    c = collector()
    proposal = {"action": "restart_service", "target": "checkout", "parameters": {}, "evidence_ids": ["get_metric:M-ghost"], "risk": "low"}
    body = report_payload(evidence_ids=["search_logs:L-1"], proposal=proposal)["report"]
    assert not c.submit(body).accepted
    assert c.submit(body).accepted and c.report.status == "unverified" and c.report.proposal is None


def test_an_id_from_another_request_does_not_resolve():
    other = EvidenceRegistry()
    other.add("search_logs", "checkout", "L-77", "x")
    c = collector()
    assert c.report is None
    assert not c.submit(report_payload(evidence_ids=["search_logs:L-77"])["report"]).accepted


def test_schema_violations_are_rejected_with_a_readable_message():
    c = collector()
    bad = {"summary": "", "hypotheses": [], "surprise": 1}
    res = c.submit(bad)
    assert not res.accepted and "schema" in res.message
    assert not c.submit({**report_payload()["report"], "status": "complete"}).accepted  # the model cannot set status


def test_hypotheses_are_ranked_by_confidence():
    c = collector()
    body = report_payload(evidence_ids=["search_logs:L-1"])["report"]
    body["hypotheses"] = [{"text": "low", "confidence": 0.1}, {"text": "high", "confidence": 0.9}]
    c.submit(body)
    assert [h.text for h in c.report.hypotheses] == ["high", "low"]


def test_no_root_cause_means_incomplete_and_a_proposal_without_cause_is_refused():
    c = collector()
    proposal = {"action": "restart_service", "target": "checkout", "parameters": {}, "evidence_ids": ["search_logs:L-1"], "risk": "low"}
    assert not c.submit(report_payload(root_cause=None, proposal=proposal)["report"]).accepted
    assert c.submit(report_payload(root_cause=None)["report"]).accepted
    assert c.report.status == "incomplete"


def test_proposal_rule_violation_is_returned_to_the_model():
    def deny(spec):
        raise ProposalRejected("deployment 'D-9' was not returned by list_deployments in this incident")

    c = collector(validate=deny)
    proposal = {"action": "rollback_deployment", "target": "D-9", "parameters": {}, "evidence_ids": ["search_logs:L-1"], "risk": "low"}
    res = c.submit(report_payload(evidence_ids=["search_logs:L-1"], proposal=proposal)["report"])
    assert not res.accepted and "D-9" in res.message and c.report is None


def test_submit_has_no_external_side_effect_and_finalize_creates_the_proposal():
    created = []
    c = collector()
    proposal = {"action": "restart_service", "target": "checkout", "parameters": {}, "evidence_ids": ["search_logs:L-1"], "risk": "low"}
    c.submit(report_payload(evidence_ids=["search_logs:L-1"], proposal=proposal)["report"])
    assert created == [] and c.report.proposal_id is None
    c.finalize(lambda spec: created.append(spec) or "P-1")
    assert c.report.proposal_id == "P-1" and len(created) == 1


def test_second_report_is_refused():
    c = collector()
    body = report_payload(evidence_ids=["search_logs:L-1"])["report"]
    assert c.submit(body).accepted
    assert not c.submit(body).accepted
