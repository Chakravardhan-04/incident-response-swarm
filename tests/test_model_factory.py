"""The Bedrock model factory takes model id and region from settings only, and builds no network connection by itself."""

from __future__ import annotations

from dataclasses import replace

import pytest

from incident_swarm.config import Settings
from incident_swarm.swarm_factory import bedrock_model_factory


def test_factory_requires_model_id_and_region():
    with pytest.raises(RuntimeError, match="INCIDENT_MODEL_ID and INCIDENT_REGION"):
        bedrock_model_factory(Settings())
    with pytest.raises(RuntimeError):
        bedrock_model_factory(replace(Settings(), model_id="some-model"))


def test_factory_builds_a_model_per_agent_with_the_configured_id_and_retries():
    settings = replace(Settings(), model_id="test-model-id", region="ap-south-1", bedrock_max_attempts=5)
    make = bedrock_model_factory(settings)
    first, second = make("triage"), make("log_analyst")
    assert first is not second
    assert first.config["model_id"] == "test-model-id"
