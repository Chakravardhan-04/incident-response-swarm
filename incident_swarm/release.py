"""What exactly is running: model pin, prompt version, code release. Written to the audit log and the final event.

The prompt version is a hash of every agent prompt as built from the configured limits, so any prompt or limit change
shows up as a new version in the logs, and tests/golden/release.json must be updated on purpose (make golden-update).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .agents import build_prompts
from .config import Settings

DEFAULT_MODEL_ID = "in.anthropic.claude-haiku-4-5-20251001-v1:0"  # the pin scripts/deploy.sh uses unless INCIDENT_MODEL_ID is set


def prompt_hashes(settings: Settings) -> dict[str, str]:
    """sha256 (first 16 hex characters) of each agent prompt."""
    return {name: hashlib.sha256(text.encode()).hexdigest()[:16] for name, text in sorted(build_prompts(settings).items())}


def prompt_version(settings: Settings) -> str:
    """One short id for the whole prompt set."""
    return hashlib.sha256(json.dumps(prompt_hashes(settings), sort_keys=True).encode()).hexdigest()[:12]


def release_info(settings: Settings) -> dict[str, Any]:
    return {
        "release_id": settings.release_id,
        "git_sha": settings.git_sha,
        "model_id": settings.model_id,
        "agent_models": dict(settings.agent_model_ids),
        "prompt_version": prompt_version(settings),
        "prompt_cache": settings.prompt_cache,
    }
