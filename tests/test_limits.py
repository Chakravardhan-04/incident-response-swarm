"""R6: every cap has a test. The result names the limit and says status incomplete."""

from __future__ import annotations

from conftest import call, final, handoff, investigate, make_service, run, say


def rotation(agents: list[str]) -> dict:
    """Each agent hands to the next in a ring, never finishing."""
    scripts = {a: [handoff(agents[(i + 1) % len(agents)], "next"), say()] for i, a in enumerate(agents)}
    return scripts


async def test_max_handoffs_stops_a_three_agent_ring(tmp_path):
    scripts = rotation(["log_analyst", "metrics_analyst", "deployment_reviewer"])
    scripts["triage"] = [handoff("log_analyst"), say()]
    service = make_service(tmp_path, scripts, cycle={"log_analyst", "metrics_analyst", "deployment_reviewer"})
    events = await run(service, investigate("A_bad_deployment", "checkout"))
    end = final(events)
    assert end["status"] == "incomplete" and end["limit"] == "max_handoffs"
    assert len(end["path"]) == 8
    assert any(e["type"] == "limit_reached" and e["limit"] == "max_handoffs" for e in events)
    assert end["report"]["status"] == "incomplete" and end["report"]["timeline"]  # partial investigation is included


async def test_max_iterations_when_it_is_the_tighter_limit(tmp_path):
    scripts = rotation(["log_analyst", "metrics_analyst", "deployment_reviewer"])
    scripts["triage"] = [handoff("log_analyst"), say()]
    service = make_service(
        tmp_path, scripts, cycle={"log_analyst", "metrics_analyst", "deployment_reviewer"}, max_handoffs=20, max_iterations=5
    )
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    assert end["limit"] == "max_iterations" and len(end["path"]) == 5


async def test_ping_pong_between_two_agents_is_detected(tmp_path):
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [handoff("metrics_analyst"), say()],
        "metrics_analyst": [handoff("log_analyst"), say()],
    }
    service = make_service(tmp_path, scripts, cycle={"log_analyst", "metrics_analyst"})
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    assert end["status"] == "incomplete" and end["limit"] == "ping_pong"
    assert len(end["path"]) < 8  # stopped before the handoff cap


async def test_execution_timeout(tmp_path):
    scripts = {"triage": [{**handoff("log_analyst"), "delay": 0.5}, say()], "log_analyst": [handoff("metrics_analyst"), say()]}
    service = make_service(tmp_path, scripts, execution_timeout_s=0.3, node_timeout_s=5)
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    assert end["status"] == "incomplete" and end["limit"] == "execution_timeout"


async def test_node_timeout(tmp_path):
    scripts = {"triage": [{**say("slow"), "delay": 1.0}]}
    service = make_service(tmp_path, scripts, node_timeout_s=0.2)
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    assert end["status"] == "incomplete" and end["limit"] == "node_timeout"


async def test_tool_call_cap_cancels_calls_beyond_the_limit(tmp_path):
    spam = [call("search_logs", service="checkout", query="", minutes=5)] * 25
    scripts = {"triage": [handoff("log_analyst"), say()], "log_analyst": [*spam, say()]}
    service = make_service(tmp_path, scripts, max_tool_calls_per_turn=0)  # 0 turns the per-turn cap off, to test the request cap alone
    events = await run(service, investigate("A_bad_deployment", "checkout"))
    end = final(events)
    assert end["status"] == "incomplete" and end["limit"] == "max_tool_calls"
    calls = [r for r in service.audit.read() if r["type"] == "tool_call"]
    assert len(calls) == 25
    assert sum(not r["cancelled"] for r in calls) == 20
    assert sum(r["cancelled"] for r in calls) == 5


async def test_per_turn_cap_cancels_extra_calls_without_using_the_request_budget(tmp_path):
    batch = [call("search_logs", service="checkout", query="", minutes=5)] * 7
    scripts = {"triage": [handoff("log_analyst"), say()], "log_analyst": [*batch, say()]}
    service = make_service(tmp_path, scripts)
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    calls = [r for r in service.audit.read() if r["type"] == "tool_call" and r["agent"] == "log_analyst"]
    assert [r["cancelled"] for r in calls] == [False] * 4 + [True] * 3
    assert end["limit"] is None  # the per-turn cap tells the agent to hand off; it does not stop the investigation
    assert end["status"] == "incomplete"  # this script never reaches the planner


async def test_per_turn_cap_starts_again_on_the_next_turn(tmp_path):
    four = [call("search_logs", service="checkout", query="", minutes=5)] * 4
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [*four, handoff("metrics_analyst"), say(), *four, say()],
        "metrics_analyst": [handoff("log_analyst"), say()],
    }
    service = make_service(tmp_path, scripts)
    await run(service, investigate("A_bad_deployment", "checkout"))
    calls = [r for r in service.audit.read() if r["type"] == "tool_call" and r["agent"] == "log_analyst"]
    assert len(calls) == 8 and not any(r["cancelled"] for r in calls)


async def test_the_planner_may_send_work_back_only_once(tmp_path):
    scripts = {
        "triage": [handoff("remediation_planner"), say()],
        "remediation_planner": [handoff("log_analyst", "need logs"), say(), handoff("metrics_analyst", "need more"), say("stopped")],
        "log_analyst": [handoff("remediation_planner"), say()],
    }
    service = make_service(tmp_path, scripts)
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    planner = [r for r in service.audit.read() if r["type"] == "handoff" and r["from_agent"] == "remediation_planner"]
    assert [r["cancelled"] for r in planner] == [False, True]
    assert end["path"] == ["triage", "remediation_planner", "log_analyst", "remediation_planner"]


async def test_limit_hit_means_no_proposal_is_stored(tmp_path):
    scripts = {
        "triage": [handoff("log_analyst"), say()],
        "log_analyst": [handoff("metrics_analyst"), say()],
        "metrics_analyst": [handoff("log_analyst"), say()],
    }
    service = make_service(tmp_path, scripts, cycle={"log_analyst", "metrics_analyst"})
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    assert "proposal_id" not in end
    assert not any(r["type"] == "proposal" for r in service.audit.read())


async def test_description_over_8000_characters_is_rejected_before_any_model_call(tmp_path):
    service = make_service(tmp_path, {})
    events = await run(service, investigate("A_bad_deployment", "checkout", description="x" * 8001))
    assert events == [{"type": "error", "code": "invalid_request", "message": "description is longer than 8000 characters"}]
    ok = await run(service, investigate("A_bad_deployment", "checkout", description="x" * 8000))
    assert final(ok)["operation"] == "investigate"
