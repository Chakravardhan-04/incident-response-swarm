"""Scripted model: each agent gets a fixed list of responses, so paths are deterministic."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from strands.models import Model


def say(text: str = "done") -> dict:
    return {"text": text}


def call(tool: str, **tool_input: Any) -> dict:
    return {"tool": tool, "input": tool_input}


def slow(seconds: float, step: dict) -> dict:
    return {**step, "delay": seconds}


def handoff(to: str, message: str = "next", evidence_ids: list[str] | None = None) -> dict:
    return call("handoff_to_agent", agent_name=to, message=message, context={"evidence_ids": evidence_ids or []})


class ScriptedModel(Model):
    """Each step is ONE model response: a tool call or text. `cycle=True` repeats the script forever."""

    def __init__(self, steps: list[dict], cycle: bool = False, tokens: int = 1) -> None:
        self.steps = list(steps)
        self.cycle = cycle
        self.tokens = tokens  # input tokens reported for every model call
        self.calls = 0

    def update_config(self, **model_config: Any) -> None:
        pass

    def get_config(self) -> Any:
        return {"model_id": "scripted"}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):  # pragma: no cover
        raise NotImplementedError
        yield {}

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs) -> AsyncIterator[dict]:
        if self.calls < len(self.steps):
            step = self.steps[self.calls]
        elif self.cycle and self.steps:
            step = self.steps[self.calls % len(self.steps)]
        else:
            step = say("done")
        self.calls += 1
        if step.get("delay"):
            await asyncio.sleep(step["delay"])
        yield {"messageStart": {"role": "assistant"}}
        if "tool" in step:
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": f"tu-{self.calls}", "name": step["tool"]}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(step["input"])}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": step["text"]}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": self.tokens, "outputTokens": 1, "totalTokens": self.tokens + 1},
                "metrics": {"latencyMs": 1},
            }
        }
