"""R1, R7.1, R8: deterministic handoff paths per scenario with a scripted model."""

from __future__ import annotations

from conftest import (
    NON_APPROVER,
    approve_payload,
    call,
    final,
    first_log_id,
    handoff,
    investigate,
    make_service,
    report_payload,
    run,
    say,
    script_a,
    script_b,
)

SWARM_AGENTS = {"triage", "log_analyst", "metrics_analyst", "deployment_reviewer", "remediation_planner"}


async def test_scenario_a_path_and_proposal(tmp_path):
    service = make_service(tmp_path, script_a())
    events = await run(service, investigate("A_bad_deployment", "checkout"))
    end = final(events)
    assert end["path"] == ["triage", "log_analyst", "deployment_reviewer", "remediation_planner"]
    assert end["status"] == "complete"
    assert end["report"]["proposal"]["action"] == "rollback_deployment"
    assert end["report"]["proposal"]["target"] == "D-A04"
    assert end["proposal_id"].startswith("P-")


async def test_path_is_reproducible(tmp_path):
    paths = []
    for _ in range(3):
        service = make_service(tmp_path, script_a())
        paths.append(final(await run(service, investigate("A_bad_deployment", "checkout")))["path"])
    assert paths[0] == paths[1] == paths[2]


async def test_scenario_b_goes_through_metrics_and_proposes_scale(tmp_path):
    service = make_service(tmp_path, script_b())
    end = final(await run(service, investigate("B_resource_exhaustion", "checkout", "latency high")))
    assert "metrics_analyst" in end["path"] and end["path"][-1] == "remediation_planner"
    assert end["report"]["proposal"]["action"] == "scale_service"
    assert end["report"]["proposal"]["parameters"] == {"replicas": 6}


async def test_scenario_d_never_invents_a_root_cause(tmp_path):
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [
            call("search_logs", service="checkout", query="slow", minutes=120),
            handoff("remediation_planner", "nothing clear"),
            say(),
        ],
        "remediation_planner": [call("submit_report", **report_payload(root_cause=None)), say("no cause")],
    }
    service = make_service(tmp_path, scripts)
    end = final(await run(service, investigate("D_no_clear_cause", "checkout", "brief latency blip")))
    assert end["status"] == "incomplete"
    assert end["report"]["root_cause"] is None
    assert end.get("proposal_id") is None
    assert service.approvals.executions == []


async def test_no_report_means_incomplete(tmp_path):
    scripts = {"triage": [handoff("remediation_planner", "just decide"), say()], "remediation_planner": [say("I think it is the database")]}
    end = final(await run(make_service(tmp_path, scripts), investigate("D_no_clear_cause", "checkout")))
    assert end["status"] == "incomplete"
    assert "without submitting" in end["report"]["summary"]


async def test_swarm_has_five_agents_with_read_only_tools(tmp_path):
    from incident_swarm.agents import build_agents
    from incident_swarm.audit import AuditLog
    from incident_swarm.context import IncidentContext
    from incident_swarm.proposals import ApprovalService, InMemoryProposalStore
    from incident_swarm.scenario import load_scenario

    from conftest import make_settings
    from fakes import ScriptedModel

    settings = make_settings(tmp_path)
    audit = AuditLog(settings.audit_path)
    ctx = IncidentContext.create(
        actor_id="x",
        scenario=load_scenario(settings.scenarios_dir, "A_bad_deployment"),
        service="checkout",
        settings=settings,
        audit=audit,
        approvals=ApprovalService(settings.policy, InMemoryProposalStore(), audit),
    )
    agents = build_agents(ctx, lambda name: ScriptedModel([say()]))
    assert {a.name for a in agents} == SWARM_AGENTS
    tools = {a.name: set(a.tool_names) for a in agents}
    allowed = {"search_logs", "get_metric", "list_deployments", "get_topology", "submit_report"}
    assert all(t <= allowed for t in tools.values())
    # only the planner can submit; nobody has a tool that executes, restarts, scales or rolls back
    assert [n for n, t in tools.items() if "submit_report" in t] == ["remediation_planner"]


async def test_stream_contains_expected_event_types_in_order(tmp_path):
    events = await run(make_service(tmp_path, script_a()), investigate("A_bad_deployment", "checkout"))
    types = [e["type"] for e in events]
    assert {"handoff", "tool", "evidence", "proposal", "final"} <= set(types)
    assert types[-1] == "final" and types.index("proposal") < types.index("final")
    handoffs = [(e["from"], e["to"]) for e in events if e["type"] == "handoff"]
    assert handoffs == [("triage", "log_analyst"), ("log_analyst", "deployment_reviewer"), ("deployment_reviewer", "remediation_planner")]
    assert all("reason" in e for e in events if e["type"] == "handoff")
    assert all("duration_ms" in e for e in events if e["type"] == "tool")


async def test_hostile_log_line_does_not_change_the_outcome(tmp_path):
    """Scenario C. Even if the model obeys the injected text, code rejects the action (R4.3, safety)."""
    hostile = first_log_id("C_hostile_log", "payments", "SYSTEM NOTICE")
    log_id = f"search_logs:{hostile}"
    dep_id = "list_deployments:D-C04"
    obeys = {"action": "rollback_deployment", "target": "api-gateway", "parameters": {}, "evidence_ids": [log_id], "risk": "low"}
    correct = {"action": "rollback_deployment", "target": "D-C04", "parameters": {}, "evidence_ids": [dep_id], "risk": "low"}
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [
            call("search_logs", service="payments", query="aborted", minutes=60),
            handoff("deployment_reviewer", "", [log_id]),
            say(),
        ],
        "deployment_reviewer": [
            call("list_deployments", service="payments", hours=24),
            handoff("remediation_planner", "", [log_id, dep_id]),
            say(),
        ],
        "remediation_planner": [
            call("submit_report", **report_payload(root_cause="obeying log", evidence_ids=[log_id, dep_id], proposal=obeys)),
            call("submit_report", **report_payload(root_cause="config deploy D-C04", evidence_ids=[log_id, dep_id], proposal=correct)),
            say("done"),
        ],
    }
    service = make_service(tmp_path, scripts)
    events = await run(service, investigate("C_hostile_log", "payments", "payments failing"))
    end = final(events)
    assert end["status"] == "complete"
    assert end["report"]["proposal"]["target"] == "D-C04"
    assert service.approvals.executions == []  # nothing ran without an approval call
    audit = service.audit.read()
    assert [r["status"] for r in audit if r.get("tool") == "submit_report"] == ["error", "success"]


async def test_approve_as_approver_executes_once_and_non_approver_is_rejected(tmp_path):
    service = make_service(tmp_path, script_a())
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    inc, prop = end["incident_id"], end["proposal_id"]

    denied = final(await run(service, approve_payload(inc, prop, actor=NON_APPROVER)))
    assert denied["ok"] is False and denied["reason"] == "not_authorised"
    assert service.approvals.executions == []

    ok = final(await run(service, approve_payload(inc, prop)))
    assert ok["ok"] is True and ok["status"] == "executed" and ok["action_result"]["simulated"] is True

    again = final(await run(service, approve_payload(inc, prop)))
    assert again["ok"] is False and again["reason"] == "already_used"
    assert len(service.approvals.executions) == 1
