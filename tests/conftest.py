from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from incident_swarm.config import Limits, Settings
from incident_swarm.service import IncidentService

from fakes import ScriptedModel, call, handoff, say

ROOT = Path(__file__).resolve().parent.parent
APPROVER = "alice"
NON_APPROVER = "bob"


def fixture_json(scenario: str, name: str):
    return json.loads((ROOT / "scenarios" / scenario / name).read_text())


def first_log_id(scenario: str, service: str, term: str) -> str:
    rows = [json.loads(line) for line in (ROOT / "scenarios" / scenario / "logs.jsonl").read_text().splitlines()]
    return next(r["id"] for r in rows if r["service"] == service and term in r["message"])


def last_metric_id(scenario: str, service: str, metric: str) -> str:
    return fixture_json(scenario, "metrics.json")[service][metric][-1]["id"]


def make_settings(tmp_path: Path, **limit_overrides) -> Settings:
    return replace(
        Settings(), audit_path=tmp_path / "audit.jsonl", approvers=frozenset({APPROVER}), limits=replace(Limits(), **limit_overrides)
    )


def make_service(tmp_path: Path, scripts: dict, *, cycle: set[str] = frozenset(), tokens: int = 1, **limit_overrides) -> IncidentService:
    settings = make_settings(tmp_path, **limit_overrides)

    def model_for(agent: str) -> ScriptedModel:
        return ScriptedModel(scripts.get(agent, [say()]), cycle=agent in cycle, tokens=tokens)

    return IncidentService(settings, model_factory=model_for)


async def run(service: IncidentService, payload: dict) -> list[dict]:
    return [e async for e in service.handle(payload)]


def investigate(scenario: str, service: str, description: str = "checkout is failing", actor: str = NON_APPROVER) -> dict:
    return {"operation": "investigate", "actor_id": actor, "scenario": scenario, "service": service, "description": description}


def approve_payload(incident_id: str, proposal_id: str, actor: str = APPROVER, decision: str = "approve") -> dict:
    return {"operation": "approve", "actor_id": actor, "incident_id": incident_id, "proposal_id": proposal_id, "decision": decision}


def final(events: list[dict]) -> dict:
    return next(e for e in reversed(events) if e["type"] == "final")


def report_payload(summary="s", root_cause="cause", evidence_ids=(), proposal=None, justification=None) -> dict:
    body = {
        "summary": summary,
        "timeline": [{"ts": "11:38", "event": "deploy"}],
        "hypotheses": [{"text": "h", "confidence": 0.8}],
        "root_cause": root_cause,
        "evidence_ids": list(evidence_ids),
    }
    if proposal:
        body["proposal"] = proposal
    if justification:
        body["justification"] = justification
    return {"report": body}


# ---- scripted scenarios (the expected path of the demo script) -----------------------------
def script_a() -> dict:
    log_id = f"search_logs:{first_log_id('A_bad_deployment', 'checkout', 'NullPointer')}"
    dep_id = "list_deployments:D-A04"
    proposal = {"action": "rollback_deployment", "target": "D-A04", "parameters": {}, "evidence_ids": [dep_id], "risk": "low"}
    return {
        "triage": [handoff("log_analyst", "errors on checkout"), say()],
        "log_analyst": [
            call("search_logs", service="checkout", query="NullPointer", minutes=30),
            handoff("deployment_reviewer", "errors began 11:41", [log_id]),
            say(),
        ],
        "deployment_reviewer": [
            call("list_deployments", service="checkout", hours=24),
            handoff("remediation_planner", "deploy 2.14.0 at 11:38", [log_id, dep_id]),
            say(),
        ],
        "remediation_planner": [
            call("submit_report", **report_payload(root_cause="deployment D-A04", evidence_ids=[log_id, dep_id], proposal=proposal)),
            say("submitted"),
        ],
    }


def script_b() -> dict:
    metric_id = f"get_metric:{last_metric_id('B_resource_exhaustion', 'inventory', 'cpu_percent')}"
    log_id = f"search_logs:{first_log_id('B_resource_exhaustion', 'inventory', 'saturated')}"
    error_id = f"search_logs:{first_log_id('B_resource_exhaustion', 'inventory', 'timed out')}"  # an ERROR line: the hard signal
    proposal = {
        "action": "scale_service",
        "target": "inventory",
        "parameters": {"replicas": 6},
        "evidence_ids": [metric_id, log_id],
        "risk": "low",
    }
    return {
        "triage": [handoff("metrics_analyst", "latency alarm"), say()],
        "metrics_analyst": [
            call("get_metric", service="inventory", name="cpu_percent", minutes=60),
            handoff("log_analyst", "cpu saturated", [metric_id]),
            say(),
        ],
        "log_analyst": [
            call("search_logs", service="inventory", query="worker", minutes=60),
            handoff("remediation_planner", "pool saturated, requests time out", [metric_id, log_id, error_id]),
            say(),
        ],
        "remediation_planner": [
            call(
                "submit_report",
                **report_payload(root_cause="inventory cpu exhaustion", evidence_ids=[metric_id, log_id, error_id], proposal=proposal),
            ),
            say("submitted"),
        ],
    }
