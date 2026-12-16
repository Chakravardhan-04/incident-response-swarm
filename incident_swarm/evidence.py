"""Evidence registry: everything a tool returned during one request.

A report may only cite evidence ids that are in the registry of the same request (R3.2).
The registry is created per request and never shared.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

SOURCE_BY_TOOL = {
    "search_logs": "logs",
    "get_metric": "metrics",
    "list_deployments": "deployments",
    "get_topology": "topology",
}
# Sources that count as independent support for a root cause (R5.1).
SUPPORTING_SOURCES = frozenset({"logs", "metrics", "deployments"})


@dataclass(frozen=True)
class Evidence:
    evidence_id: str  # "<tool>:<fixture id>", e.g. "search_logs:L-0050"
    tool: str
    source: str
    service: str
    ref: str  # fixture id of the log line, metric point or deployment
    summary: str


class EvidenceRegistry:
    def __init__(self, on_add: Callable[[Evidence], object] | None = None) -> None:
        self._items: dict[str, Evidence] = {}
        self._on_add = on_add

    def add(self, tool: str, service: str, ref: str, summary: str) -> Evidence:
        evidence_id = f"{tool}:{ref}"
        existing = self._items.get(evidence_id)
        if existing:
            return existing
        item = Evidence(evidence_id, tool, SOURCE_BY_TOOL[tool], service, ref, summary[:200])
        self._items[evidence_id] = item
        if self._on_add:
            self._on_add(item)
        return item

    def get(self, evidence_id: str) -> Evidence | None:
        return self._items.get(evidence_id)

    def __contains__(self, evidence_id: object) -> bool:
        return evidence_id in self._items

    def __len__(self) -> int:
        return len(self._items)

    def ids(self) -> list[str]:
        return list(self._items)

    def unresolved(self, evidence_ids: list[str]) -> list[str]:
        return [e for e in evidence_ids if e not in self._items]

    def sources(self, evidence_ids: list[str]) -> set[str]:
        """Distinct supporting sources among the given ids (unknown ids are ignored)."""
        found = {self._items[e].source for e in evidence_ids if e in self._items}
        return found & SUPPORTING_SOURCES

    def services(self) -> set[str]:
        return {e.service for e in self._items.values() if e.source in SUPPORTING_SOURCES}

    def deployment_ids(self) -> set[str]:
        return {e.ref for e in self._items.values() if e.source == "deployments"}
