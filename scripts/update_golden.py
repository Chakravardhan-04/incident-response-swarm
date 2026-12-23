#!/usr/bin/env python3
"""Rewrite tests/golden/release.json after you changed a prompt, a limit or the model pin ON PURPOSE.

make golden-update      then review `git diff tests/golden/release.json`, run `make eval` against AWS, and commit both.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from incident_swarm.config import Settings  # noqa: E402
from incident_swarm.release import DEFAULT_MODEL_ID, prompt_hashes, prompt_version  # noqa: E402


def snapshot() -> dict[str, object]:
    settings = Settings()
    return {"model_id": DEFAULT_MODEL_ID, "prompt_version": prompt_version(settings), "prompts": prompt_hashes(settings)}


if __name__ == "__main__":
    path = ROOT / "tests" / "golden" / "release.json"
    path.write_text(json.dumps(snapshot(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")
