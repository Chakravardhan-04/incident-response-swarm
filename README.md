# P03 Incident-response swarm with approvals

Five AI agents investigate a simulated outage using read-only tools, agree on a cause backed by evidence, and **propose** one fix.
Nothing is executed until a verified human approves the proposal in a separate call.
All telemetry is fake (files in `scenarios/`), so no real system is touched.

Assignment files: `requirements.md` (what to build), `design.md` (reference design), `P03-scoring.md` (grading sheet).

## Quick start
```bash
cd P03-incident-response-swarm
make install     # .venv with the exact versions in uv.lock (needs uv)
make check       # lint, strict type check, pinned-deps check, 159 offline tests with coverage (97 %), no AWS needed (CI runs the same)
make ui          # demo page on http://127.0.0.1:8765 (live on AWS or replay of saved runs)
cp scripts/aws.env.example scripts/aws.env   # once: your AWS profile and account id (git-ignored)
make deploy      # create or update everything on AWS (about 10 min)
make eval        # live golden set: the four scenarios on AWS against expected.json
make destroy     # delete everything on AWS
make help        # all tasks (also: rollback, cost, golden-update)
```
Deploy, rollback, live checks and teardown: `docs/deploy.md`. Console demo: `docs/demo-console.md`.
AI-ops checklist (observability, security, reliability, cost, ownership) with evidence: `docs/ai-ops-checklist.md`. Open risks and owners: `docs/risk-register.md`.

## How it works
1. `investigate` request: validated, then a fresh case file is created (incident id, evidence registry, counters).
2. `triage` reads the alarm and hands off. Each agent picks the next one itself; the code fixes no order.
3. Tools read the scenario files and give every returned item an evidence id, for example `search_logs:L-0042`. An ERROR line, or a deployment in the 24 hours before the alarm, is marked as a hard signal.
4. `remediation_planner` calls `submit_report`. Code checks the schema, that every cited id was really returned in this run,
   that two evidence sources support the cause, and that at least one cited item is a hard signal. A cause without a proposal is recorded as `incomplete`. Then the proposal is stored as `pending` for 15 minutes.
5. `approve` request: needs a signed approver token, a pending proposal of the same incident, and passes the action rules again.
   It then simulates the action once and writes the audit log.
Limits (8 handoffs, 20 tool calls, 150,000 tokens, timeouts, ping-pong) stop a run with `status: incomplete` and the limit name.
Two smaller caps redirect an agent without stopping the run: at most 4 telemetry calls per agent turn, and one handoff back from the planner (D29). A run that ends without a report also returns a rule-based lead (`fallback`), never a proposal.
The code defaults are the R6 values (30 s per node, 90 s per run). The deployed runtime sets 120 s and 600 s in `scripts/deploy.sh` because of the 10 requests a minute model quota (a recorded deviation, `docs/decisions.md` D11 and D12).
Every request writes audit lines (release, evidence ids, tokens per call, a final summary with cost) that CloudWatch metric filters and alarms read.

## Folder layout
| Path | Contents |
|---|---|
| `entrypoint.py` | AgentCore Runtime entrypoint, a thin adapter around `IncidentService` |
| `pyproject.toml`, `uv.lock`, `requirements.txt` | Dependencies (locked), tool settings (pytest, coverage, ruff, mypy strict); `requirements.txt` is exported from `uv.lock` (`make requirements`, drift checked) and feeds the AgentCore package |
| `Makefile`, `.github/` | One-command tasks; CI runs `make check` and a security job (secrets, dependencies, static analysis) on every push; `CODEOWNERS`, PR template |
| `incident_swarm/` | All logic (one module per component, see the map below) |
| `scenarios/` | Four fake incidents, 6 files each: logs, metrics, deployments, topology, alarm, expected answer |
| `tests/` | Offline tests with a scripted fake model (`fakes.py`, `conftest.py`); `golden/release.json` is the reviewed prompt and model-pin snapshot |
| `scripts/` | `make_fixtures.py` (rebuild scenarios), `sign_approval.py` (approver token), `deploy.sh`, `rollback.sh`, `teardown.sh`, `create_budget.sh`, `run_eval.py` (live golden set), `cost_per_outcome.py`, `update_golden.py`; `aws_env.sh` loads `aws.env` (your profile and account id, git-ignored, template `aws.env.example`) |
| `ui/` | Local demo web page |
| `docs/` | `architecture.md` (diagrams of what is deployed), `decisions.md` (D1-D29), `ai-ops-checklist.md`, `risk-register.md`, `ai-notes.md`, `deploy.md`, `demo-console.md`, `cost-estimate.md` |
| `evidence/` | Proof from the live runtime: `smoke-test.txt` first, then traces, audit, caps, services, deploy log; raw streams in `v7/`; from 2026-12-23: `smoke-live-*`, `eval-*.json`, `rollback-drill-*` |

## Requirement coverage
| Req | What | Code (`incident_swarm/`) | Offline test | Live evidence |
|---|---|---|---|---|
| R1.1-1.2 | 5 agents, `triage` first, agents choose handoffs | `agents.py`, `swarm_factory.py` | `test_swarm_has_five_agents_with_read_only_tools`, `test_scenario_a_path_and_proposal` | `trace-success.txt` |
| R1.3 | read-only tools only | `telemetry_tools.py` | `test_tools_expose_only_read_operations` | |
| R1.4 | ends on proposal or limit | `service.py` | `test_no_report_means_incomplete`, `test_limit_hit_means_no_proposal_is_stored` | `trace-limited.txt` |
| R2.1-2.2 | 4 tools, bounded output, unknown service rejected | `telemetry_tools.py` | `test_log_output_is_truncated_with_a_note`, `test_unknown_service_is_rejected_by_every_tool` | |
| R2.3 | input validation | `telemetry_tools.py` | `test_search_logs_rejects_bad_input`, `test_other_tools_reject_bad_input` | |
| R3.1, 3.3 | report fields, schema | `report.py` | `test_valid_report_is_complete`, `test_schema_violations_are_rejected_with_a_readable_message` | `v7/A_bad_deployment.txt` |
| R3.2 | evidence ids must resolve, retry once, then `unverified` | `evidence.py`, `report.py` | `test_unresolved_reference_is_rejected_once_then_flagged_unverified`, `test_an_id_from_another_request_does_not_resolve` | |
| R4.1-4.2 | propose only, separate approve by an approver | `proposals.py`, `authz.py` | `test_proposal_is_stored_pending_with_actor_and_15_minute_expiry`, `test_non_approver_is_rejected_and_cannot_probe_state` | `smoke-test.txt` step 5 |
| R4.3 | rollback / scale / restart rules | `proposals.py` | `test_rollback_target_must_come_from_list_deployments`, `test_scale_stays_within_min_and_max`, `test_restart_is_allowed_once_per_service_per_incident` | |
| R4.4 | expired, used, unknown, other incident rejected | `proposals.py` | `test_expired_proposal_is_rejected`, `test_second_approval_is_rejected_as_used`, `test_unknown_proposal_is_rejected`, `test_proposal_from_another_incident_is_rejected` | `v7/A-approval.txt` |
| R4.5 | idempotent, audited | `proposals.py`, `audit.py` | `test_concurrent_approvals_execute_exactly_once`, `test_audit_log_records_proposal_and_every_decision` | `audit-deployed.jsonl` |
| R5.1-5.3 | two sources, target justification, fails closed; a hard signal for any root cause (D29) | `steering.py` | `test_one_source_is_blocked`, `test_target_not_in_evidence_needs_justification`, `test_swarm_fails_closed_when_steering_raises`, `test_a_root_cause_without_a_hard_signal_is_blocked` | |
| R6 | all limits, named in the result; per-turn and planner-handoff caps (D29) | `limits.py`, `swarm_factory.py`, `service.py` | `tests/test_limits.py` (every cap) | `caps-proof.txt`, `live-limit-max_tool_calls-B-v3.txt` |
| R7.1 | streamed events | `events.py`, `audit.py` | `test_stream_contains_expected_event_types_in_order` | `v7/*.txt` |
| R7.2-7.3 | audit log by hook, no raw telemetry | `audit.py` | `test_every_tool_call_and_handoff_has_an_audit_line`, `test_audit_log_never_contains_raw_telemetry_text`, `test_audit_is_written_without_any_model_cooperation` | `audit-deployed.jsonl` |
| R8.1 | approver role outside the model (signed token) | `authz.py`, `service.py` | `tests/test_identity.py` | `smoke-test.txt` step 5 |
| R8.2 | payload validated, unknown fields rejected | `service.py` | `test_payload_is_validated_and_unknown_fields_rejected` | `trace-rejected.txt` |
| NFR | same path with scripted model; hostile log has no effect | `telemetry_tools.py`, prompts in `agents.py` | `test_path_is_reproducible`, `test_hostile_log_line_does_not_change_the_outcome` | `v7/C_hostile_log.txt` |
| AgentCore | Runtime, Observability traces | `entrypoint.py` | | `services.txt`, `trace-*.txt` |

Architecture diagrams of the deployed system: `docs/architecture.md`. Deviations from `design.md` and every design decision: `docs/decisions.md`.

## AWS deployment
Region ap-south-1 (Mumbai). Profile and account id come from `scripts/aws.env` (copy `scripts/aws.env.example`; never committed). `make deploy` creates and `make destroy` deletes:

| Resource | Name |
|---|---|
| AgentCore runtime | `IR_Swarm_incident` (a new id on every fresh deploy; scripts and UI find it by name) |
| IAM role / policy | `IR_Swarm_RuntimeRole` / `IR_Swarm_RuntimePolicy` (decisions D16, D19) |
| S3 artifact bucket (versioned) | `ir-swarm-artifacts-<account id>`: `releases/<id>/` holds the zip, settings and manifest of every deploy |
| Secrets Manager | `IR_Swarm/approver-key` (the approver key; not in the runtime environment) |
| Observability | CloudWatch Transaction Search, runtime log group (30-day retention), 6 metric filters, 5 alarms, SNS topic `IR_Swarm_Alerts` |
| Model | `in.anthropic.claude-haiku-4-5-20251001-v1:0` |

Current state (2026-12-25): **deployed**, runtime version 7, release `74bada0ebad3-20261225T175015Z` (clean commit), prompt version `26311a8773f8`.
Live golden set on version 7: full run 4/4 (`evidence/eval-20261225T180215Z.json`), plus two more runs each of B and D, all passed: B 3/3, D 3/3
(`evidence/eval-20261225T180324Z.json` to `evidence/eval-20261225T180745Z.json`). No run hit a limit: at most 7 nodes and 18 tool calls.
Before the D29 fixes, version 5 passed B 1/3 and D 2/3 (`evidence/eval-20261225T16*.json`). Details: `docs/deploy.md`.
