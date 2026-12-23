"""Per-request state. Everything a tool or hook needs hangs off this object.

A new IncidentContext (and a new swarm) is built for every investigate request, so
evidence, counters and reports cannot leak between requests (decision D1).
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .audit import AuditLog
from .config import Settings
from .events import EventSink
from .evidence import Evidence, EvidenceRegistry
from .proposals import ApprovalService
from .report import ProposalSpec, ReportCollector
from .scenario import Scenario
from .telemetry_tools import TelemetryService
from .usage import UsageTracker


@dataclass
class IncidentContext:
    request_id: str
    incident_id: str
    actor_id: str
    scenario: Scenario
    service: str
    settings: Settings
    sink: EventSink
    audit: AuditLog
    approvals: ApprovalService
    registry: EvidenceRegistry
    telemetry: TelemetryService
    collector: ReportCollector
    usage: UsageTracker = field(default_factory=UsageTracker)
    started_at: float = field(default_factory=time.monotonic)
    tool_calls: int = 0
    limit_hit: str | None = None
    node_durations: dict[str, float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def create(
        cls, *, actor_id: str, scenario: Scenario, service: str, settings: Settings, audit: AuditLog, approvals: ApprovalService
    ) -> IncidentContext:
        sink = EventSink()
        request_id = f"R-{uuid.uuid4().hex[:12]}"
        incident_id = f"I-{uuid.uuid4().hex[:12]}"

        def on_evidence(e: Evidence) -> None:
            sink.emit("evidence", evidence_id=e.evidence_id, source=e.source, service=e.service)
            # What the agents were shown: ids only, never the telemetry text itself (R7.3).
            audit.record(
                "evidence", request_id=request_id, incident_id=incident_id, evidence_id=e.evidence_id, source=e.source, service=e.service
            )

        registry = EvidenceRegistry(on_add=on_evidence)

        def validate(spec: ProposalSpec) -> None:
            approvals.validate(spec, incident_id, frozenset(registry.deployment_ids()), scenario.services)

        return cls(
            request_id=request_id,
            incident_id=incident_id,
            actor_id=actor_id,
            scenario=scenario,
            service=service,
            settings=settings,
            sink=sink,
            audit=audit,
            approvals=approvals,
            registry=registry,
            telemetry=TelemetryService(scenario, registry, settings.bounds),
            collector=ReportCollector(registry, validate),
        )

    def hit_limit(self, name: str, **detail: Any) -> bool:
        """Record the first limit that fired. Returns True if this call was the first."""
        with self.lock:
            if self.limit_hit is not None:
                return False
            self.limit_hit = name
        self.sink.emit("limit_reached", limit=name, **detail)
        self.audit.record("limit_reached", request_id=self.request_id, incident_id=self.incident_id, limit=name, **detail)
        return True

    def ids(self) -> dict[str, str]:
        return {"request_id": self.request_id, "incident_id": self.incident_id}
