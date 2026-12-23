#!/usr/bin/env python3
"""Cost per successful outcome, from the audit log (not cost per API call).

    .venv/bin/python scripts/cost_per_outcome.py audit/audit.jsonl                 # a local audit file
    .venv/bin/python scripts/cost_per_outcome.py --log-group /aws/bedrock-agentcore/runtimes/<id>-DEFAULT --days 7

Outcomes, counted per investigation (the `investigation_finished` line) and joined to approvals by incident id:
  verified   status complete: a report whose evidence all resolved
  actioned   verified, and a human approved its proposal and it ran once (decision D22)
Cost is the estimate written by the code (tokens x configured price). Wasted spend is the cost of runs that ended incomplete or unverified.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any


def read_file(path: Path) -> list[dict[str, Any]]:
    return parse(path.read_text(encoding="utf-8").splitlines())


def parse(lines: list[str]) -> list[dict[str, Any]]:
    records = []
    for line in lines:
        line = line.strip()
        if line.startswith("AUDIT "):  # lines written before decision D22 had a prefix
            line = line[6:]
        if line.startswith("{"):
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and "type" in rec:
                records.append(rec)
    return records


def read_cloudwatch(log_group: str, days: int) -> list[dict[str, Any]]:
    import boto3

    session = boto3.Session(profile_name=os.environ.get("IR_AWS_PROFILE"), region_name=os.environ.get("IR_AWS_REGION", "ap-south-1"))
    logs = session.client("logs")
    start = int((time.time() - days * 86400) * 1000)
    lines: list[str] = []
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {
            "logGroupName": log_group,
            "startTime": start,
            "filterPattern": '{ $.type = "investigation_finished" || $.type = "approval" }',
        }
        if token:
            kwargs["nextToken"] = token
        page = logs.filter_log_events(**kwargs)
        lines += [e["message"] for e in page["events"]]
        token = page.get("nextToken")
        if not token:
            return parse(lines)


def summarise(records: list[dict[str, Any]]) -> dict[str, Any]:
    finished = {r["incident_id"]: r for r in records if r["type"] == "investigation_finished"}
    executed = {r["incident_id"] for r in records if r["type"] == "approval" and r.get("outcome") == "executed"}
    total_cost = sum(float(r.get("est_cost_usd") or 0) for r in finished.values())
    verified = [r for r in finished.values() if r["status"] == "complete"]
    actioned = [r for r in verified if r["incident_id"] in executed]
    wasted = sum(float(r.get("est_cost_usd") or 0) for r in finished.values() if r["status"] != "complete")

    def per(count: int) -> float | None:
        return round(total_cost / count, 4) if count else None

    return {
        "investigations": len(finished),
        "verified_outcomes": len(verified),
        "actioned_outcomes": len(actioned),
        "total_est_cost_usd": round(total_cost, 4),
        "cost_per_verified_outcome_usd": per(len(verified)),
        "cost_per_actioned_outcome_usd": per(len(actioned)),
        "cost_per_investigation_usd": per(len(finished)),
        "wasted_cost_usd": round(wasted, 4),
        "limit_hits": sum(1 for r in finished.values() if r.get("limit")),
        "total_tokens": sum(int(r.get("total_tokens") or 0) for r in finished.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("audit_file", nargs="?", type=Path)
    parser.add_argument("--log-group")
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    if bool(args.audit_file) == bool(args.log_group):
        parser.error("give either an audit file or --log-group")
    records = read_file(args.audit_file) if args.audit_file else read_cloudwatch(args.log_group, args.days)
    print(json.dumps(summarise(records), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
