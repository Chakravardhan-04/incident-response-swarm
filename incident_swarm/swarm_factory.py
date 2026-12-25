"""Builds one Swarm per request, with the limits from config (R6)."""

from __future__ import annotations

from botocore.config import Config as BotocoreConfig
from strands import Agent
from strands.models import BedrockModel, Model
from strands.multiagent import Swarm

from .agents import ModelFactory, build_agents
from .config import Settings
from .context import IncidentContext
from .limits import SwarmLimitHook


def bedrock_model_factory(settings: Settings) -> ModelFactory:
    """Model id and region come from the environment, never from code."""
    if not settings.model_id or not settings.region:
        raise RuntimeError("INCIDENT_MODEL_ID and INCIDENT_REGION must be set to run against Bedrock")
    region = settings.region
    model_id: str = settings.model_id

    # The default of 2 retries gives up under the account's requests-per-minute quota; back off instead (decisions D12).
    client_config = BotocoreConfig(retries={"mode": "adaptive", "max_attempts": settings.bedrock_max_attempts})

    def make(_agent_name: str) -> Model:
        # Every agent uses the same pinned model (decision D20). The agent name stays in the signature so tests can script each agent.
        return BedrockModel(model_id=model_id, region_name=region, temperature=0.0, boto_client_config=client_config)

    return make


def build_swarm(ctx: IncidentContext, model_for: ModelFactory) -> Swarm:
    limits = ctx.settings.limits
    agents: list[Agent] = build_agents(ctx, model_for)
    return Swarm(
        agents,
        entry_point=agents[0],
        max_handoffs=limits.max_handoffs,
        max_iterations=limits.max_iterations,
        execution_timeout=limits.execution_timeout_s,
        node_timeout=limits.node_timeout_s,
        repetitive_handoff_detection_window=limits.ping_pong_window,
        repetitive_handoff_min_unique_agents=limits.ping_pong_min_unique,
        hooks=[SwarmLimitHook(ctx)],
    )
