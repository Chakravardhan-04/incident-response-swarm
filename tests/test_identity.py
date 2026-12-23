"""Deployed approver identity (R8.1, decision D3): the role comes from a signed token, not from the payload."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from incident_swarm.audit import AuditLog
from incident_swarm.authz import SignedTokenAuthenticator, sign_approval
from incident_swarm.config import Settings
from incident_swarm.service import IncidentService

from conftest import approve_payload, final, investigate, make_settings, run, script_a
from fakes import ScriptedModel

KEY = "test-key-not-a-secret"


def signed_service(tmp_path) -> IncidentService:
    settings = replace(make_settings(tmp_path), approver_key=KEY)
    scripts = script_a()
    return IncidentService(settings, model_factory=lambda agent: ScriptedModel(scripts.get(agent, [])))


def token(actor: str, incident: str, proposal: str, key: str = KEY) -> str:
    return sign_approval(key, actor, f"{incident}:{proposal}")


async def proposal_of(service) -> tuple[str, str]:
    end = final(await run(service, investigate("A_bad_deployment", "checkout")))
    return end["incident_id"], end["proposal_id"]


def test_valid_token_grants_role_and_wrong_inputs_do_not():
    auth = SignedTokenAuthenticator(KEY)
    good = sign_approval(KEY, "alice", "I-1:P-1")
    assert "approver" in auth.authenticate("alice", proof=good, scope="I-1:P-1").roles
    assert auth.authenticate("mallory", proof=good, scope="I-1:P-1").roles == frozenset()  # other actor
    assert auth.authenticate("alice", proof=good, scope="I-1:P-2").roles == frozenset()  # other proposal
    assert auth.authenticate("alice", proof=sign_approval("other", "alice", "I-1:P-1"), scope="I-1:P-1").roles == frozenset()
    assert auth.authenticate("alice", proof=None, scope="I-1:P-1").roles == frozenset()
    assert auth.authenticate("alice", proof="", scope="I-1:P-1").roles == frozenset()


def test_empty_key_is_refused():
    with pytest.raises(ValueError):
        SignedTokenAuthenticator("")


async def test_claiming_an_approver_id_without_a_token_is_rejected(tmp_path):
    service = signed_service(tmp_path)
    inc, prop = await proposal_of(service)
    denied = final(await run(service, approve_payload(inc, prop, actor="alice")))
    assert denied["ok"] is False and denied["reason"] == "not_authorised"
    assert service.approvals.executions == []


async def test_forged_and_misbound_tokens_are_rejected(tmp_path):
    service = signed_service(tmp_path)
    inc, prop = await proposal_of(service)
    for bad in (token("alice", inc, prop, key="wrong"), token("bob", inc, prop), token("alice", inc, "P-other")):
        payload = {**approve_payload(inc, prop, actor="alice"), "approval_token": bad}
        assert final(await run(service, payload))["reason"] == "not_authorised"
    assert service.approvals.executions == []


async def test_malformed_token_is_an_invalid_request(tmp_path):
    service = signed_service(tmp_path)
    inc, prop = await proposal_of(service)
    events = await run(service, {**approve_payload(inc, prop), "approval_token": "zzz"})
    assert events[0]["type"] == "error" and events[0]["code"] == "invalid_request"


async def test_valid_token_executes_once_and_is_audited_with_the_actor(tmp_path):
    service = signed_service(tmp_path)
    inc, prop = await proposal_of(service)
    payload = {**approve_payload(inc, prop, actor="alice"), "approval_token": token("alice", inc, prop)}
    ok = final(await run(service, payload))
    assert ok["ok"] is True and ok["status"] == "executed"
    again = final(await run(service, payload))
    assert again["reason"] == "already_used"
    approvals = [e for e in service.audit.read() if e["type"] == "approval" and e["outcome"] == "executed"]
    assert len(approvals) == 1 and approvals[0]["actor_id"] == "alice"


def test_settings_read_key_from_environment(monkeypatch):
    monkeypatch.setenv("INCIDENT_APPROVER_KEY", "k")
    monkeypatch.setenv("INCIDENT_AUDIT_STDOUT", "1")
    s = Settings.from_env()
    assert s.approver_key == "k" and s.audit_stdout is True
    monkeypatch.delenv("INCIDENT_APPROVER_KEY")
    assert Settings.from_env().approver_key is None


def test_audit_can_mirror_to_stdout_for_cloudwatch(tmp_path, capsys):
    log = AuditLog(tmp_path / "a.jsonl", mirror_stdout=True)
    log.record("tool_call", tool="search_logs")
    out = capsys.readouterr().out
    assert out.startswith('{"ts":') and json.loads(out)["type"] == "tool_call" and '"tool":"search_logs"' in out
    quiet = AuditLog(tmp_path / "b.jsonl")
    quiet.record("tool_call", tool="x")
    assert capsys.readouterr().out == ""


def test_deployed_mode_refuses_to_start_without_an_approver_key(tmp_path):
    settings = replace(make_settings(tmp_path), require_signed_approvals=True, approver_key=None)
    with pytest.raises(RuntimeError, match="INCIDENT_APPROVER_KEY"):
        IncidentService(settings)


def test_deployed_mode_with_a_key_uses_signed_tokens(tmp_path):
    settings = replace(make_settings(tmp_path), require_signed_approvals=True, approver_key=KEY)
    assert isinstance(IncidentService(settings).authenticator, SignedTokenAuthenticator)


def test_settings_read_the_signed_approvals_flag_from_the_environment(monkeypatch):
    monkeypatch.setenv("INCIDENT_REQUIRE_SIGNED_APPROVALS", "1")
    assert Settings.from_env().require_signed_approvals is True
    monkeypatch.delenv("INCIDENT_REQUIRE_SIGNED_APPROVALS")
    assert Settings.from_env().require_signed_approvals is False
