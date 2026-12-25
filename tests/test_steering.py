"""R5: evidence sufficiency, target consistency, and fail-closed behaviour."""

from __future__ import annotations

from strands.vended_plugins.steering import Guide, Proceed

from incident_swarm.config import Settings
from incident_swarm.evidence import EvidenceRegistry
from incident_swarm.scenario import load_scenario
from incident_swarm.steering import PlannerSteering
from incident_swarm.telemetry_tools import TelemetryService

from conftest import call, final, first_log_id, handoff, investigate, make_service, report_payload, run, say


def reg() -> EvidenceRegistry:
    r = EvidenceRegistry()
    r.add("search_logs", "checkout", "L-1", "ERROR e", signal=True)
    r.add("get_metric", "checkout", "M-1", "m")
    r.add("list_deployments", "checkout", "D-1", "d")
    r.add("get_topology", "checkout", "checkout", "t")
    return r


def tool_use(**report) -> dict:
    return {"name": "submit_report", "input": report_payload(**report)}


async def steer(handler, tu):
    return await handler.steer_before_tool(agent=None, tool_use=tu)


async def test_one_source_is_blocked():
    action = await steer(PlannerSteering(reg()), tool_use(evidence_ids=["search_logs:L-1"]))
    assert isinstance(action, Guide) and "At least 2" in action.reason


async def test_two_log_lines_are_still_one_source():
    r = reg()
    r.add("search_logs", "checkout", "L-2", "e")
    action = await steer(PlannerSteering(r), tool_use(evidence_ids=["search_logs:L-1", "search_logs:L-2"]))
    assert isinstance(action, Guide)


async def test_topology_does_not_count_as_support():
    action = await steer(PlannerSteering(reg()), tool_use(evidence_ids=["search_logs:L-1", "get_topology:checkout"]))
    assert isinstance(action, Guide)


async def test_unresolved_ids_do_not_count_as_support():
    action = await steer(PlannerSteering(reg()), tool_use(evidence_ids=["search_logs:L-1", "get_metric:M-fake"]))
    assert isinstance(action, Guide)


async def test_an_id_without_its_tool_name_is_named_in_the_guidance_and_still_blocked():
    action = await steer(PlannerSteering(reg()), tool_use(evidence_ids=["search_logs:L-1", "M-1"]))
    assert isinstance(action, Guide) and "['M-1']" in action.reason and "tool name before the colon" in action.reason


async def test_two_sources_proceed():
    action = await steer(PlannerSteering(reg()), tool_use(evidence_ids=["search_logs:L-1", "get_metric:M-1"]))
    assert isinstance(action, Proceed)


async def test_a_root_cause_without_a_hard_signal_is_blocked():
    r = reg()
    r.add("search_logs", "checkout", "L-2", "WARN slow")
    action = await steer(PlannerSteering(r), tool_use(evidence_ids=["search_logs:L-2", "get_metric:M-1"]))
    assert isinstance(action, Guide) and "ERROR log line or a deployment" in action.reason and "root_cause=null" in action.reason


def test_a_recent_deployment_is_a_hard_signal_and_an_old_one_is_not():
    for name, dep, expected in (("A_bad_deployment", "D-A04", True), ("D_no_clear_cause", "D-D01", False)):
        r = EvidenceRegistry()
        TelemetryService(load_scenario(Settings().scenarios_dir, name), r, Settings().bounds).list_deployments("checkout", 168)
        assert r.get(f"list_deployments:{dep}").signal is expected


def test_scenario_d_has_no_hard_signal_in_any_log_line():
    r = EvidenceRegistry()
    tools = TelemetryService(load_scenario(Settings().scenarios_dir, "D_no_clear_cause"), r, Settings().bounds)
    for service in ("checkout", "inventory", "payments", "api-gateway"):
        tools.search_logs(service, "", 1440)
    assert len(r) > 0 and not r.has_signal(r.ids())


async def test_no_root_cause_needs_no_support():
    assert isinstance(await steer(PlannerSteering(reg()), tool_use(root_cause=None)), Proceed)


async def test_other_tools_are_not_steered():
    assert isinstance(await steer(PlannerSteering(reg()), {"name": "search_logs", "input": {}}), Proceed)


async def test_target_not_in_evidence_needs_justification():
    proposal = {"action": "restart_service", "target": "payments", "parameters": {}, "evidence_ids": ["search_logs:L-1"], "risk": "low"}
    ids = ["search_logs:L-1", "get_metric:M-1"]
    handler = PlannerSteering(reg())
    blocked = await steer(handler, tool_use(evidence_ids=ids, proposal=proposal))
    assert isinstance(blocked, Guide) and "no evidence mentions" in blocked.reason
    allowed = await steer(handler, tool_use(evidence_ids=ids, proposal=proposal, justification="payments is checkout's only upstream"))
    assert isinstance(allowed, Proceed)


async def test_rollback_target_resolves_to_its_service():
    proposal = {"action": "rollback_deployment", "target": "D-1", "parameters": {}, "evidence_ids": ["list_deployments:D-1"], "risk": "low"}
    action = await steer(PlannerSteering(reg()), tool_use(evidence_ids=["search_logs:L-1", "list_deployments:D-1"], proposal=proposal))
    assert isinstance(action, Proceed)


async def test_fails_closed_when_the_rule_raises(monkeypatch):
    handler = PlannerSteering(reg())

    def boom(self, tu):
        raise RuntimeError("registry offline")

    monkeypatch.setattr(PlannerSteering, "_evaluate", boom)
    action = await steer(handler, tool_use(evidence_ids=["search_logs:L-1", "get_metric:M-1"]))
    assert isinstance(action, Guide) and "blocked" in action.reason


async def test_fails_closed_on_malformed_input():
    action = await steer(PlannerSteering(reg()), {"name": "submit_report", "input": "not a dict"})
    assert isinstance(action, Guide)


async def test_steering_blocks_and_planner_recovers_in_a_real_swarm(tmp_path):
    log_id = f"search_logs:{first_log_id('A_bad_deployment', 'checkout', 'NullPointer')}"
    dep_id = "list_deployments:D-A04"
    prop = {"action": "rollback_deployment", "target": "D-A04", "parameters": {}, "evidence_ids": [dep_id], "risk": "low"}
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [
            call("search_logs", service="checkout", query="NullPointer", minutes=30),
            handoff("remediation_planner", "", [log_id]),
            say(),
        ],
        "deployment_reviewer": [
            call("list_deployments", service="checkout", hours=24),
            handoff("remediation_planner", "", [dep_id]),
            say(),
        ],
        "remediation_planner": [
            call(
                "submit_report", **report_payload(root_cause="deploy", evidence_ids=[log_id], proposal=prop)
            ),  # lists a deployment never fetched: one source only
            handoff("deployment_reviewer", "need deployments"),
            say("waiting"),
            call("submit_report", **report_payload(root_cause="deploy", evidence_ids=[log_id, dep_id], proposal=prop)),
            say("ok"),
        ],
    }
    service = make_service(tmp_path, scripts)
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    submits = [r for r in service.audit.read() if r.get("tool") == "submit_report"]
    assert [r["cancelled"] for r in submits] == [True, False]
    assert end["status"] == "complete" and end["report"]["proposal"]["target"] == "D-A04"


async def test_swarm_fails_closed_when_steering_raises(tmp_path, monkeypatch):
    def boom(self, tu):
        raise RuntimeError("boom")

    monkeypatch.setattr(PlannerSteering, "_evaluate", boom)
    log_id = f"search_logs:{first_log_id('A_bad_deployment', 'checkout', 'NullPointer')}"
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [
            call("search_logs", service="checkout", query="NullPointer", minutes=30),
            handoff("remediation_planner", "", [log_id]),
            say(),
        ],
        "remediation_planner": [call("submit_report", **report_payload(root_cause="x", evidence_ids=[log_id])), say("stuck")],
    }
    service = make_service(tmp_path, scripts)
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    submits = [r for r in service.audit.read() if r.get("tool") == "submit_report"]
    assert submits and all(r["cancelled"] for r in submits)
    assert end["status"] == "incomplete" and "proposal_id" not in end


async def test_required_source_count_comes_from_the_constructor():
    ids = ["search_logs:L-1", "get_metric:M-1"]
    assert isinstance(await steer(PlannerSteering(reg(), min_sources=2), tool_use(evidence_ids=ids)), Proceed)
    action = await steer(PlannerSteering(reg(), min_sources=3), tool_use(evidence_ids=ids))
    assert isinstance(action, Guide) and "At least 3 different sources" in action.reason
