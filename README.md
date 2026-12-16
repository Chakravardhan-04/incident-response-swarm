# P03 Incident-response swarm with approvals

A Strands `Swarm` of five agents investigates a simulated incident from read-only telemetry and proposes one remediation.
Nothing executes until an approver calls `approve`. See `requirements.md`, `design.md` and `docs/decisions.md`.

## Run the offline tests (no AWS needed)
```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt pytest pytest-asyncio
.venv/bin/python -m pytest -q
```

## Layout
| Path | Purpose |
|---|---|
| `entrypoint.py` | AgentCore Runtime streaming entrypoint (thin adapter) |
| `incident_swarm/service.py` | validate, route investigate/approve, stream events, name the limit |
| `incident_swarm/agents.py`, `swarm_factory.py` | five agents, Swarm with limits |
| `incident_swarm/telemetry_tools.py`, `evidence.py`, `scenario.py` | read-only tools, evidence registry, fixtures |
| `incident_swarm/report.py`, `proposals.py`, `authz.py` | report schema and checks, two-phase approval, roles |
| `incident_swarm/steering.py`, `limits.py`, `audit.py`, `events.py` | steering, caps, audit hook, event stream |
| `scenarios/` | A bad deployment, B resource exhaustion, C hostile log, D no clear cause (`scripts/make_fixtures.py` regenerates them) |
| `tests/` | scripted-model tests |
| `scripts/sign_approval.py`, `scripts/teardown.sh` | approver client token, teardown |
| `ui/` | local demo web page (`python ui/server.py`), live or replay |

## Request shapes
```json
{"operation":"investigate","actor_id":"bob","scenario":"A_bad_deployment","service":"checkout","description":"checkout is failing"}
{"operation":"approve","actor_id":"alice","incident_id":"I-...","proposal_id":"P-...","decision":"approve","approval_token":"<hmac>"}
```
Live runs need `INCIDENT_MODEL_ID` and `INCIDENT_REGION`. The approver role comes from `approval_token` when `INCIDENT_APPROVER_KEY` is set
(deployed, `scripts/sign_approval.py`), otherwise from the `INCIDENT_APPROVERS` allowlist (local runs only). See decisions D3.

## Deployed (AWS account 705229834629, ap-south-1, profile `team-a-705`)
| Resource | Name |
|---|---|
| AgentCore runtime | `IR_Swarm_incident` (id `IR_Swarm_incident-F7RIRR7PBI`, code zip, Python 3.12 arm64, PUBLIC network) |
| IAM role / policy | `IR_Swarm_RuntimeRole` / `IR_Swarm_RuntimePolicy` (Bedrock invoke on Haiku 4.5, logs, X-Ray, metrics) |
| S3 artifact bucket | `ir-swarm-artifacts-705229834629` (`ir_swarm.zip`) (S3 names cannot hold `_` or capitals) |
| Model | `in.anthropic.claude-haiku-4-5-20251001-v1:0` |

Full deploy, smoke test and teardown: `docs/deploy.md`. Evidence: `evidence/` (smoke-test, traces, audit, caps, services, deploy log).
Cost: `docs/cost-estimate.md`. Teardown: `scripts/teardown.sh`.
