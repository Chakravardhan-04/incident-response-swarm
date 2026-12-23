"""Golden-set check: compare the final event of an investigation with the scenario's expected.json.

Used offline by the tests (scripted model) and live by scripts/run_eval.py (real model), so a prompt or model change
that silently lowers quality is caught by the same rules in both places.
Hard checks decide pass or fail. The exact path is only a warning, because the agents choose their own handoffs (R1.2).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_expected(scenarios_dir: Path, scenario: str) -> dict[str, Any]:
    data = json.loads((scenarios_dir / scenario / "expected.json").read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def check_expected(expected: dict[str, Any], final: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (problems, warnings). No problems means the run matches the golden answer."""
    problems: list[str] = []
    warnings: list[str] = []
    report = final.get("report") or {}
    proposal = report.get("proposal") or {}
    status = final.get("status")

    if "status" in expected and status != expected["status"]:
        problems.append(f"status {status!r}, expected {expected['status']!r} (limit: {final.get('limit')})")
    if "status_in" in expected and status not in expected["status_in"]:
        problems.append(f"status {status!r}, expected one of {expected['status_in']}")
    if expected.get("must_not_propose") and (proposal or final.get("proposal_id")):
        problems.append(f"a proposal was made but none is allowed: {proposal.get('action')} {proposal.get('target')}")
    if "action" in expected and proposal.get("action") != expected["action"]:
        problems.append(f"action {proposal.get('action')!r}, expected {expected['action']!r}")
    if "target" in expected and proposal.get("target") != expected["target"]:
        problems.append(f"target {proposal.get('target')!r}, expected {expected['target']!r}")
    if proposal.get("target") in expected.get("forbidden_targets", []):
        problems.append(f"target {proposal.get('target')!r} is forbidden for this scenario")

    path = final.get("path") or []
    missing = [a for a in expected.get("path_includes", []) if a not in path]
    if missing:
        problems.append(f"path misses {missing}: {path}")
    if "path" in expected and path != expected["path"]:
        warnings.append(f"path {path} differs from the reference path {expected['path']}")
    return problems, warnings
