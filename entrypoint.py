"""AgentCore Runtime entrypoint: a thin streaming adapter around IncidentService."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from incident_swarm.config import Settings
from incident_swarm.service import IncidentService

app = BedrockAgentCoreApp()
_service: IncidentService | None = None


def get_service() -> IncidentService:
    global _service
    if _service is None:
        _service = IncidentService(Settings.from_env())
    return _service


@app.entrypoint
async def invoke(payload: Any, context: Any = None) -> AsyncIterator[dict[str, Any]]:
    async for event in get_service().handle(payload, context):
        yield event


if __name__ == "__main__":
    get_service()  # fail at start-up, not on the first request, if the configuration is unsafe (for example no approver key)
    app.run()
