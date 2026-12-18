"""Agent prompts are built from config, so the numbers they state match the limits the code enforces."""

from __future__ import annotations

from dataclasses import replace

from incident_swarm.agents import build_prompts
from incident_swarm.config import Limits, ProposalPolicy, Settings

AGENTS = {"triage", "log_analyst", "metrics_analyst", "deployment_reviewer", "remediation_planner"}


def test_every_agent_gets_a_prompt_with_the_shared_rules():
    prompts = build_prompts(Settings())
    assert set(prompts) == AGENTS
    assert all("Rules for every agent:" in text for text in prompts.values())


def test_prompt_numbers_follow_the_configured_limits():
    settings = replace(
        Settings(),
        limits=replace(Limits(), max_tool_calls=33, tool_calls_per_turn_hint=5),
        policy=replace(ProposalPolicy(), scale_min=2, scale_max=7, min_evidence_sources=3),
    )
    prompts = build_prompts(settings)
    assert "budget of 33 tool calls" in prompts["triage"]
    assert "at most 5 tool calls" in prompts["log_analyst"]
    planner = prompts["remediation_planner"]
    assert "replicas between 2 and 7" in planner
    assert "at least three different sources" in planner and "Once you hold three sources" in planner


def test_defaults_state_the_numbers_the_scenarios_were_tuned_with():
    planner = build_prompts(Settings())["remediation_planner"]
    assert "at least two different sources" in planner and "replicas between 1 and 10" in planner
    assert "budget of 20 tool calls" in planner and "at most 4 tool calls" in planner
