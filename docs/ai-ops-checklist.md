# AI-ops checklist: answers and evidence

Audited 2026-12-23 against the code and the live deployment (account 705229834629, ap-south-1, runtime `IR_Swarm_incident` version 3, release `b1be5133e264-dirty-20261223T045047Z`).
Each answer says what exists, where to see it, and what is still open (the open items are in `docs/risk-register.md`).
**Met** = in place and tested. **Met, with a limit** = in place, with a stated limit. **Open** = not done, with an owner.

## Observability and evals (Operational Excellence)

| Question | Status | Answer and evidence |
|---|---|---|
| Do you log or trace prompts, model versions, retrieved context and tool calls, not just HTTP status? | **Met, with a limit** | One JSON audit line per event, written by code and mirrored to CloudWatch (D22): `investigation_started` (model id, **prompt version hash**, git sha, release id), `tool_call` (tool, validated arguments, agent, duration), `handoff`, `evidence` (id, source, service: what the agents were shown), `model_call` (tokens per call), `proposal`, `approval`, `limit_reached`, `investigation_finished` (status, limit, tokens, cost, duration). AgentCore traces show `invoke_swarm > invoke_agent > execute_tool` (D14). **Limit:** the prompt *text* and raw telemetry are deliberately not logged (D17, they can hold customer data); the prompt is identified by its hash, and the text is in git at that release. Test: `test_audit_records_release_evidence_ids_usage_and_the_finish`. Live: `evidence/smoke-live-2026-12-23.txt`, CloudWatch filter `{ $.type = "investigation_finished" }`. |
| Is there a golden test set that catches silent quality drops after a model or prompt update? | **Met** | Four scenarios with `expected.json` (`scenarios/`). Offline: `test_prompts_and_model_pin_match_the_reviewed_snapshot` fails when any prompt, prompt-visible limit or the model pin changes without `make golden-update` (D24). Live: `make eval` runs all four on the real model against the same checker (`incident_swarm/evals.py`) and writes `evidence/eval-*.json`; 4/4 passed on 2026-12-23 (`evidence/eval-20261223T050328Z.json`) and again after the rollback drill. |
| Are prompts, configs and model pins versioned, with a rollback plan? | **Met** | Prompts and limits are in git and hashed into a prompt version (D24). The model pin is `INCIDENT_MODEL_ID`; its only default is the deploy-time one in `scripts/deploy.sh`, and the golden snapshot test reads it from there (the runtime code has no default, D20). Every deploy stores `releases/<id>/ir_swarm.zip`, `env.json` (settings without secrets) and `manifest.json` in the versioned S3 bucket (D25). `bash scripts/rollback.sh <id>` redeploys one. Drill: `evidence/rollback-drill-2026-12-23.txt`. The running release is built from a clean commit (R9 closed). |

## Boundaries and permissions (Security)

| Question | Status | Answer and evidence |
|---|---|---|
| Are write, money and delete actions enforced in backend code and IAM, never just in the prompt? | **Met** | The agents have only read tools. A proposal is stored by service code after the run, and `ApprovalService` re-validates the action, the single use, the expiry and the incident, under a lock, before it executes anything (R4, `proposals.py`). The approver role comes from an HMAC token checked in code (D3). The runtime role has no write action on any customer resource: model invoke on the pinned models, read of one secret, logs, traces, one metric namespace (D16). Live: spoofed approver `not_authorised`, signed approval `executed` once, repeat `already_used` (`evidence/smoke-live-2026-12-23.txt`). Actions are simulated, so no real change exists to protect yet. **Limit:** the key is a shared secret (R1). |
| Is untrusted input (emails, PDFs, web pages, tool output) isolated from instructions? | **Met, with a limit** | Tool output sits in `<untrusted-data>` blocks with angle brackets and control characters neutralised (R2.3, D13). The on-call description and alarm text now sit in a block whose tag has a fresh random nonce per request, and cannot close it (D23). The rules tell every agent that this text is data. Test: `test_the_model_sees_the_description_only_inside_the_nonce_block`; scenario C injects an instruction in a log line and the outcome is unchanged (golden eval, live). **Limit:** a model can still be influenced by text it reads. The damage it can do is bounded by the code rules above (R7 in the register). |
| Do AI-generated PRs still go through human review, secret and dependency scans, and tests? | **Met, with a limit** | CI runs `make check` (lint, strict types, 151 tests, 95 % coverage gate) and a `security` job: gitleaks (secrets, full history), pip-audit (pinned dependencies), bandit (static analysis) (D27). `CODEOWNERS` names the owner for approval, limit, prompt, IAM and CI files; the PR template asks for a regression test for any changed resilience behaviour and for the golden diff on prompt changes. Branch protection on `main` (turned on 2026-12-23) requires a PR, one code-owner review and both CI jobs. **Limit:** admins can bypass it, because there is one maintainer (R4). |

## Failure and recovery (Reliability)

| Question | Status | Answer and evidence |
|---|---|---|
| What happens on timeouts, 429s, and empty or malformed model responses? | **Met** | 429: adaptive retries, 8 attempts (D12). Timeouts: the code defaults are the R6 values (30 s per node, 90 s per run); the deployed runtime overrides them to 120 s and 600 s in `deploy.sh` because of the model quota, a recorded deviation (D11, D12); ping-pong and handoff caps; each ends `incomplete` and names the limit (R6). Malformed report: schema validation, evidence ids checked, one retry, then `unverified` with no proposal (R3). Empty response or no report: `incomplete`, no proposal, plus a rule-based lead for the on-call person (D21). Live: one run on 2026-12-23 ended with no report and returned the hint (`fallback: true` in the audit line). Quota limit remains (R3 in the register). |
| Are multi-step agent actions idempotent, with checkpoints or safe rollbacks? | **Met, with a limit** | The only action is the approval, and it is single use under a lock; 20 concurrent approvals execute once (`test_concurrent_approvals_execute_exactly_once`). Nothing is changed by an investigation, so a failed run needs no rollback. **Limit:** proposals live in memory (D4): a restart loses pending proposals and approval then fails closed (`unknown_proposal`). No mid-run checkpoint; a failed run is started again (R2). |
| Hard step caps, wall-clock timeouts, a fallback path? | **Met** | 8 handoffs, 12 iterations, 20 tool calls, 150,000 tokens per request (D18), node and run timeouts, ping-pong detection. Each has a test (`tests/test_limits.py`, `test_token_budget_*`) and the live runs show them (`evidence/caps-proof.txt`; scenario D hit `max_tool_calls` and still passed as `incomplete`). Fallback: D21. |

## Routing and latency (Performance Efficiency)

| Question | Status | Answer and evidence |
|---|---|---|
| Are simple tasks routed away from the heaviest model? | **Met** | No agent uses a heavy model: all five run Claude Haiku 4.5, the small tier (D20). Measured token share: planner 39 %, log analyst 19 %, metrics analyst 18 %, deployment reviewer 14 %, triage 10 %. The planner needs the stronger reasoning, and a cheaper triage model would save at most a tenth, so there is no per-agent model setting. |
| Caching and streaming where users wait? | **Met for streaming, not done for caching** | Events (handoffs, tools, evidence, proposal) stream as they happen (R7.1, the demo UI uses them). There is no prompt cache and no answer cache: caching was never measured, so it is not claimed (D20). Every run creates a new incident and proposal id and the telemetry is simulated (risk R8, accepted). |

## Unit economics and energy (Cost and sustainability)

| Question | Status | Answer and evidence |
|---|---|---|
| Per-request token and step budgets, and spend alerts before the bill spikes? | **Met, with a limit** | Per request: 20 tool calls, 8 handoffs, 150,000 tokens (about 1.3 times the worst measured run, D18). Account: USD 10 monthly budget with alerts at 50, 80, 100 % actual and 100 % forecast (`evidence/budget-proof.txt`). Runtime: CloudWatch alarms on estimated cost per hour (USD 1) and per day (USD 3), limit hits, token-budget hits and unauthorised approvals (D26). **Limit:** the alert topic `IR_Swarm_Alerts` has no subscriber until `IR_ALERT_EMAIL` is set (R5). |
| Can you measure cost per successful outcome, not per API call? | **Met** | Each request ends with an `investigation_finished` line holding tokens and estimated cost. `make cost AUDIT=<file>` or `--log-group` reports cost per verified outcome (status complete), per actioned outcome (approved and executed), and the cost of runs that did not finish (D22). The estimate uses configured prices, not the invoice. |
| Could a deterministic rule, SQL query or small classifier replace an LLM step? | **Reviewed** | Yes for two steps, not adopted on purpose. The triage choice could be a lookup on the alarm text, and the fallback hint already is a rule. The assignment requires agents that choose their own handoffs (R1.2), and measured on the live runs of 2026-12-23 triage used 9.6 % of the tokens (planner 39 %, log analyst 19 %, metrics analyst 18 %, deployment reviewer 14 %), so replacing it saves at most about a tenth. Noted in D28 with the condition to revisit. |

## Trade-offs and ownership

| Question | Status | Answer |
|---|---|---|
| Which risks are High, Medium or Accepted, who owns each fix, and why was any accepted risk allowed? | **Met** | `docs/risk-register.md`. |
