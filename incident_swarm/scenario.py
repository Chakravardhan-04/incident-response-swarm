"""Scenario fixtures: load once per request, immutable afterwards."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class UnknownScenario(ValueError):
    pass


@dataclass(frozen=True)
class Scenario:
    name: str
    now: datetime
    alarm: str
    logs: tuple[dict, ...]
    metrics: dict
    deployments: tuple[dict, ...]
    topology: dict

    @property
    def services(self) -> frozenset[str]:
        return frozenset(self.topology["services"])


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def available_scenarios(scenarios_dir: Path) -> list[str]:
    if not scenarios_dir.is_dir():
        return []
    return sorted(p.name for p in scenarios_dir.iterdir() if (p / "scenario.json").is_file())


def load_scenario(scenarios_dir: Path, name: str) -> Scenario:
    # Allow-list lookup: the name is never joined to a path unless it matches a real directory.
    if name not in available_scenarios(scenarios_dir):
        raise UnknownScenario(f"unknown scenario '{name}'")
    base = scenarios_dir / name
    meta = json.loads((base / "scenario.json").read_text())
    logs = tuple(json.loads(line) for line in (base / "logs.jsonl").read_text().splitlines() if line.strip())
    return Scenario(
        name=name,
        now=parse_ts(meta["now"]),
        alarm=meta["alarm"],
        logs=logs,
        metrics=json.loads((base / "metrics.json").read_text()),
        deployments=tuple(json.loads((base / "deployments.json").read_text())),
        topology=json.loads((base / "topology.json").read_text()),
    )
