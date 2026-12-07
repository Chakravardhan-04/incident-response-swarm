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

## Request shapes
```json
{"operation":"investigate","actor_id":"bob","scenario":"A_bad_deployment","service":"checkout","description":"checkout is failing"}
{"operation":"approve","actor_id":"alice","incident_id":"I-...","proposal_id":"P-...","decision":"approve"}
```
Live runs need `INCIDENT_MODEL_ID`, `INCIDENT_REGION` and `INCIDENT_APPROVERS` (comma-separated ids, local runs only).
