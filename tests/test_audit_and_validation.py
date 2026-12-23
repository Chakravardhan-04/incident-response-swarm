"""R7.2-R7.3 audit log, R8.2 payload validation, and safety of what reaches callers."""

from __future__ import annotations

import json

import pytest

from conftest import approve_payload, final, investigate, make_service, run, script_a


async def test_every_tool_call_and_handoff_has_an_audit_line(tmp_path):
    service = make_service(tmp_path, script_a())
    events = await run(service, investigate("A_bad_deployment", "checkout"))
    lines = service.audit.read()
    tool_lines = [rec for rec in lines if rec["type"] == "tool_call"]
    handoff_lines = [rec for rec in lines if rec["type"] == "handoff"]
    assert [rec["tool"] for rec in tool_lines] == ["search_logs", "list_deployments", "submit_report"]
    assert [(rec["from_agent"], rec["to_agent"]) for rec in handoff_lines] == [
        ("triage", "log_analyst"),
        ("log_analyst", "deployment_reviewer"),
        ("deployment_reviewer", "remediation_planner"),
    ]
    assert len([e for e in events if e["type"] == "tool"]) == len(tool_lines)
    assert any(rec["type"] == "proposal" for rec in lines)
    assert all({"ts", "request_id", "incident_id"} <= set(rec) for rec in lines if rec["type"] in ("tool_call", "handoff"))
    assert len({rec["request_id"] for rec in lines}) == 1


async def test_audit_log_never_contains_raw_telemetry_text(tmp_path):
    service = make_service(tmp_path, script_a())
    await run(service, investigate("A_bad_deployment", "checkout"))
    text = service.audit.path.read_text()
    for raw in ("NullPointerException", "PricingEngine", "new promotional pricing path"):
        assert raw not in text


async def test_audit_log_is_append_only_across_requests(tmp_path):
    service = make_service(tmp_path, script_a())
    await run(service, investigate("A_bad_deployment", "checkout"))
    first = service.audit.path.read_text()
    await run(service, investigate("A_bad_deployment", "checkout"))
    second = service.audit.path.read_text()
    assert second.startswith(first) and len(second) > len(first)
    assert all(json.loads(rec) for rec in second.splitlines())


async def test_audit_is_written_without_any_model_cooperation(tmp_path):
    from conftest import say

    service = make_service(tmp_path, {"triage": [say("nothing to do")]})
    await run(service, investigate("A_bad_deployment", "checkout"))
    # Written by code: the start, one line per model call, and the finish. No tool calls, because the model made none.
    assert [rec["type"] for rec in service.audit.read()] == ["investigation_started", "model_call", "investigation_finished"]


@pytest.mark.parametrize(
    "payload,fragment",
    [
        ("not a dict", "JSON object"),
        ({}, "operation"),
        ({"operation": "delete"}, "operation"),
        ({**investigate("A_bad_deployment", "checkout"), "extra": 1}, "extra"),
        ({**investigate("A_bad_deployment", "checkout"), "actor_id": ""}, "actor_id"),
        ({**investigate("A_bad_deployment", "checkout"), "actor_id": "a b;c"}, "actor_id"),
        ({k: v for k, v in investigate("A_bad_deployment", "checkout").items() if k != "description"}, "description"),
        ({**investigate("A_bad_deployment", "checkout"), "description": 5}, "description"),
        ({**investigate("A_bad_deployment", "checkout"), "scenario": "../x"}, "scenario"),
        ({**approve_payload("I-1", "P-1"), "decision": "maybe"}, "decision"),
        ({**approve_payload("I-1", "P-1"), "role": "approver"}, "role"),
        ({k: v for k, v in approve_payload("I-1", "P-1").items() if k != "actor_id"}, "actor_id"),
    ],
)
async def test_payload_is_validated_and_unknown_fields_rejected(tmp_path, payload, fragment):
    service = make_service(tmp_path, {})
    events = await run(service, payload)
    assert len(events) == 1 and events[0]["type"] == "error" and events[0]["code"] == "invalid_request"
    assert fragment in events[0]["message"]
    assert "Traceback" not in events[0]["message"]
    assert service.audit.read() == []


async def test_unknown_scenario_and_service_fail_before_any_model_call(tmp_path):
    calls = []

    def model_for(name):
        calls.append(name)
        raise AssertionError("model must not be built")

    from incident_swarm.service import IncidentService

    from conftest import make_settings

    service = IncidentService(make_settings(tmp_path), model_factory=model_for)
    a = await run(service, investigate("Z_missing", "checkout"))
    b = await run(service, investigate("A_bad_deployment", "billing"))
    assert a[0]["code"] == "unknown_scenario" and b[0]["code"] == "unknown_service" and calls == []


async def test_missing_model_configuration_is_a_clean_error(tmp_path):
    from incident_swarm.service import IncidentService

    from conftest import make_settings

    events = await run(IncidentService(make_settings(tmp_path)), investigate("A_bad_deployment", "checkout"))
    assert events[0]["code"] == "model_not_configured"


async def test_internal_failures_do_not_leak_details(tmp_path):
    from incident_swarm.service import IncidentService

    from conftest import make_settings

    def bad_factory(name):
        raise ValueError("secret internal path /etc/shadow")

    service = IncidentService(make_settings(tmp_path), model_factory=bad_factory)
    events = await run(service, investigate("A_bad_deployment", "checkout"))
    blob = json.dumps(events)
    assert events[0]["code"] == "internal_error"
    assert "/etc/shadow" not in blob and "Traceback" not in blob


async def test_concurrent_investigations_do_not_share_state(tmp_path):
    import asyncio

    service = make_service(tmp_path, script_a())
    a, b = await asyncio.gather(
        run(service, investigate("A_bad_deployment", "checkout")), run(service, investigate("A_bad_deployment", "checkout"))
    )
    ea, eb = final(a), final(b)
    assert ea["incident_id"] != eb["incident_id"] and ea["proposal_id"] != eb["proposal_id"]
    ev_a = {e["evidence_id"] for e in a if e["type"] == "evidence"}
    ev_b = {e["evidence_id"] for e in b if e["type"] == "evidence"}
    assert ev_a == ev_b  # same fixtures, but each request recorded its own copy
    wrong = await run(service, approve_payload(ea["incident_id"], eb["proposal_id"], actor="alice"))
    assert final(wrong)["reason"] == "wrong_incident"


async def test_handoff_reason_quoting_telemetry_stays_out_of_the_audit(tmp_path):
    from fakes import handoff, say

    scripts = script_a()
    scripts["triage"] = [handoff("log_analyst", "log says NullPointerException in PricingEngine"), say()]
    service = make_service(tmp_path, scripts)
    events = await run(service, investigate("A_bad_deployment", "checkout"))
    first = next(e for e in events if e["type"] == "handoff")
    assert "PricingEngine" in first["reason"]  # the stream still carries the reason (R7.1)
    handoffs = [e for e in service.audit.read() if e["type"] == "handoff"]
    assert handoffs and all("reason" not in e and e["reason_chars"] > 0 for e in handoffs)
    assert "PricingEngine" not in service.audit.path.read_text()
