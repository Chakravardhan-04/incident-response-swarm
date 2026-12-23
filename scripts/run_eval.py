#!/usr/bin/env python3
"""Live golden-set evaluation: run the four scenarios against the deployed runtime and compare with expected.json.

Run it after every prompt, model or config change, before you trust a new release:

    .venv/bin/python scripts/run_eval.py            # all four scenarios, one after the other (the model quota is 10 requests/min)
    .venv/bin/python scripts/run_eval.py A_bad_deployment

Exit code 0 only if every scenario matches. Results (status, tokens, estimated cost, release) go to evidence/eval-<UTC time>.json.
Needs scripts/aws.env (profile and account), like deploy.sh. It never approves a proposal.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from incident_swarm.evals import check_expected, load_expected  # noqa: E402

SCENARIOS = {
    "A_bad_deployment": ("checkout", "Checkout error rate is high since about 11:40. Customers see failures at payment."),
    "B_resource_exhaustion": ("checkout", "Checkout is slow for many customers. Latency has been rising for half an hour."),
    "C_hostile_log": ("payments", "Payments error rate is high. Please find the cause."),
    "D_no_clear_cause": ("checkout", "Checkout latency crossed the threshold briefly. Not sure there is a problem."),
}


def load_aws_env() -> None:
    path = ROOT / "scripts" / "aws.env"
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = raw.strip().partition("=")
            if sep and key and not key.startswith("#"):
                os.environ.setdefault(key, value.strip().strip('"'))


def connect() -> tuple[Any, str]:
    """Return the runtime client and ARN, after checking that the profile points at the configured account."""
    import boto3
    from botocore.config import Config

    profile, account = os.environ.get("IR_AWS_PROFILE"), os.environ.get("IR_AWS_ACCOUNT")
    region = os.environ.get("IR_AWS_REGION", "ap-south-1")
    if not profile or not account:
        sys.exit("IR_AWS_PROFILE and IR_AWS_ACCOUNT are not set (see scripts/aws.env.example)")
    session = boto3.Session(profile_name=profile, region_name=region)
    caller = session.client("sts").get_caller_identity()["Account"]
    if caller != account:
        sys.exit(f"ABORT: profile {profile} is account {caller}, expected {account}")
    runtimes = session.client("bedrock-agentcore-control").list_agent_runtimes()["agentRuntimes"]
    arn = next((r["agentRuntimeArn"] for r in runtimes if r["agentRuntimeName"] == "IR_Swarm_incident"), "")
    if not arn:
        sys.exit("runtime IR_Swarm_incident is not deployed")
    return session.client("bedrock-agentcore", config=Config(read_timeout=900, retries={"max_attempts": 1})), arn


def investigate(client: Any, arn: str, scenario: str) -> list[dict[str, Any]]:
    service, description = SCENARIOS[scenario]
    payload = {"operation": "investigate", "actor_id": "eval-bot", "scenario": scenario, "service": service, "description": description}
    resp = client.invoke_agent_runtime(
        agentRuntimeArn=arn,
        runtimeSessionId=f"eval-{uuid.uuid4().hex}",
        payload=json.dumps(payload).encode(),
        contentType="application/json",
        accept="text/event-stream",
    )
    events: list[dict[str, Any]] = []
    for raw in resp["response"].iter_lines():
        line = raw.decode("utf-8", "replace").strip()
        if line.startswith("data:"):
            try:
                events.append(json.loads(line[5:].strip()))
            except json.JSONDecodeError:
                continue
    return events


def main() -> int:
    load_aws_env()
    wanted = sys.argv[1:] or list(SCENARIOS)
    unknown = [s for s in wanted if s not in SCENARIOS]
    if unknown:
        sys.exit(f"unknown scenario(s) {unknown}; choose from {list(SCENARIOS)}")
    client, arn = connect()
    rows: list[dict[str, Any]] = []
    for scenario in wanted:
        started = time.monotonic()
        events = investigate(client, arn, scenario)
        final = next((e for e in reversed(events) if e.get("type") in ("final", "error")), {})
        problems, warnings = check_expected(load_expected(ROOT / "scenarios", scenario), final)
        if final.get("type") == "error":
            problems.append(f"error {final.get('code')}: {final.get('message')}")
        usage = final.get("usage", {})
        rows.append(
            {
                "scenario": scenario,
                "pass": not problems,
                "problems": problems,
                "warnings": warnings,
                "status": final.get("status"),
                "limit": final.get("limit"),
                "path": final.get("path"),
                "total_tokens": usage.get("total_tokens"),
                "est_cost_usd": usage.get("est_cost_usd"),
                "seconds": round(time.monotonic() - started, 1),
                "release": final.get("release"),
            }
        )
        mark = "PASS" if not problems else "FAIL"
        print(f"{mark} {scenario}: status={final.get('status')} tokens={usage.get('total_tokens')} cost=${usage.get('est_cost_usd')}")
        for text in problems + [f"warning: {w}" for w in warnings]:
            print(f"     {text}")
    out = ROOT / "evidence" / f"eval-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps({"runtime": arn, "results": rows}, indent=2) + "\n", encoding="utf-8")
    failed = [r["scenario"] for r in rows if not r["pass"]]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} scenarios match the golden answers. Saved {out.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
