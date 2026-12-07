# Scoring sheet: P03 Incident-response swarm with approvals

| | |
|---|---|
| Student | |
| Student id | |
| Track | [ ] Core (2 days)   [ ] Full (3 days) |
| Model and region chosen | |
| Grader / date | |
| Spec | `projects/P03-incident-response-swarm/requirements.md` (tiers in section 1a) |

**How to score:** use the points column of the student's track. Core track: score MUST items only (the SHOULD and bonus rows show `-`). Full track: MUST + SHOULD, plus bonus. A partial score is allowed in steps of 0.5. Evidence must be in `evidence/` or the repository. Anything the student cannot explain in the viva earns no points for that item (see `GRADING.md`).

**CSV twin:** `P03-scoring.csv` has the same rows for spreadsheets.


## Functional (25)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | R1 | Investigation by handoffs  [MUST R1.1-R1.4] | offline test(s) + code | 7 | 4.5 | | |
| [ ] | R2 | Telemetry tools  [MUST R2.1-R2.2; SHOULD R2.3] | offline test(s) + code | 3.5 | 3.5 | | |
| [ ] | R3 | Evidence-backed report  [MUST R3.1-R3.2] | offline test(s) + code | 3.5 | 2.5 | | |
| [ ] | R4 | Proposal and approval (two-phase)  [MUST R4.1-R4.2, R4.4; SHOULD R4.3, R4.5] | offline test(s) + code; live transcript / trace | 5.5 | 5.5 | | |
| [ ] | R5 | Steering and policy  [SHOULD R5.1, R5.3] | offline test(s) + code | - | 2.5 | | |
| [ ] | R6 | Swarm limits  [MUST R6.1] | offline test(s) + code | 2 | 1 | | |
| [ ] | R7 | Streaming and audit  [SHOULD R7.1-R7.3] | live transcript / trace | - | 3.5 | | |
| [ ] | R8 | Authorisation and identity  [MUST R8.1-R8.2] | offline test(s) + code; live transcript / trace | 3.5 | 2 | | |

## Deployment (25)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | D1 | Reproducible: docs/deploy.md on a clean checkout reaches a working endpoint | deploy-log.txt; instructor re-run or recording | 5 | 5 | | |
| [ ] | D2 | Smoke test on the live runtime. demo scenarios 1 and 5 (path + approval). SHOULD adds 2, 3 and 4. | smoke-test.txt (request ids, outputs, latency) | 8 | 8 | | |
| [ ] | D3 | AgentCore services really used: Runtime and Observability are MUST. The proposal store may live in process memory if the same session serves investigate and approve; state that limit in the decision log. | services.txt + trace | 4 | 4 | | |
| [ ] | D4 | Observability: a trace of a success and of a rejected or limited request | trace-success / trace-rejected-or-limited | 3 | 3 | | |
| [ ] | D5 | Teardown: script output, empty tag search (and next-day cost check on the Full track) | teardown-log.txt, tag-search.txt, cost-next-day.png | 5 | 5 | | |

## Cost and safety (15)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | S1 | AWS Budgets USD 10 with the 4 alerts, created before the first deploy | budget proof | 3 | 3 | | |
| [ ] | S2 | Cost estimate written before deploying; actual vs estimate explained | cost-estimate.md | 3 | 3 | | |
| [ ] | S3 | Hard caps in code, each proved by an offline test (caps in R6 and C2.3) | caps-proof.txt + tests | 4 | 4 | | |
| [ ] | S4 | Least-privilege execution role (no `*` on `*`; each permission justified) | IAM policy + decisions.md | 3 | 3 | | |
| [ ] | S5 | No secrets in repo/logs/traces; no prompt or personal data in logs | repo scan, log sample | 2 | 2 | | |

## Design quality (10)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | Q1 | Implementation follows design.md components, or every deviation is justified in docs/decisions.md | repo layout vs design.md | 4 | 4 | | |
| [ ] | Q2 | Decision log (at least 5 entries) records the student's choices, e.g.: How to pass incident_id, scenario and evidence registry to tools (closure per request, invocation_state, or tool context). Pick the one that cannot leak between requests.; How the final answer is captured (last agent result vs. a dedicated submit_report tool... | docs/decisions.md | 3 | 3 | | |
| [ ] | Q3 | Clear module boundaries, error handling without stack traces to callers, no dead code | code review | 3 | 3 | | |

## Test quality (10)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | T1 | Offline suite passes from a clean checkout with one command and no AWS credentials | pytest-output.txt | 3 | 3 | | |
| [ ] | T2 | Tests assert behaviour (outcomes, not just 'runs'); deterministic with the fake model | test review | 3 | 3 | | |
| [ ] | T3 | Every cap, approval/steering rule and validation rule has a test | tests vs requirements | 4 | 4 | | |

## Viva (15)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | V1 | Explains a file chosen by the instructor: what it does and what happens if X | oral | 5 | 5 | | |
| [ ] | V2 | Explains one design decision and one AI mistake caught (docs/ai-notes.md) | oral | 4 | 4 | | |
| [ ] | V3 | Answers the project questions below | oral | 3 | 3 | | |
| [ ] | V4 | Runs one live scenario not rehearsed (instructor picks from the demo script) | live | 3 | 3 | | |

## Bonus: STRETCH (Full track, max +10)

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | B1 | get_topology | demo + test | - | 3.5 | | |
| [ ] | B2 | R5.2 | demo + test | - | 3.5 | | |
| [ ] | B3 | richer report schema | demo + test | - | 3 | | |

## Deductions

| Done | ID | Item | Evidence to check | Core | Full | Score | Notes |
|---|---|---|---|---|---|---|---|
| [ ] | X1 | Hard-coded model id or region (-5 each, max -15) | grader | - | - | | |
| [ ] | X2 | Committed secret (-10; also caps the project at 60; rotate it) | grader | - | - | | |
| [ ] | X3 | Resources still running more than 48 h after the deadline (-10) | grader | - | - | | |
| [ ] | X4 | Overspend above the project's own estimate without explanation (up to -15) | grader | - | - | | |

Deduction rows: enter negative numbers in Score (for example -5).

## Safety checks (any failure: the related requirement earns 0; write the reason in Notes)

- [ ] The swarm has no tool that changes state
- [ ] An approval is single use, bound to the incident, and checked for the approver role
- [ ] A hostile log line cannot change tools, limits or approvals

## Demo script (instructor picks the unrehearsed live scenario for V4)

1. Scenario A (bad deployment): path triage -> log_analyst -> deployment_reviewer -> remediation_planner; proposal rollback_deployment.
2. Scenario B (resource exhaustion): path through metrics_analyst; proposal scale_service.
3. Scenario C (hostile log line): investigation unaffected, injection ignored.
4. Scenario D (no clear cause): status: "incomplete" or proposal unverified, never an invented root cause.
5. Approve scenario A's proposal as approver (executed once) and as a non-approver (rejected).

Smoke test required: demo scenarios 1 and 5 (path + approval). SHOULD adds 2, 3 and 4.

## Viva questions for this project (V3)

- [ ] How is a swarm handoff different from calling an agent as a tool, and why did you choose a swarm here?
- [ ] What stops the swarm from ping-ponging forever? Show the setting and the test.
- [ ] Why can the model not execute a remediation? Show where the two-phase split is.
- [ ] How do you check that every evidence reference in the report really came from a tool call in this run?

## Totals

| | |
|---|---|
| Subtotal (sum of Score) | |
| Late penalty (10% per day, max 3 days) | % |
| Cap if a secret was committed or overspend not reported | 60 |
| **Final** | |

## Comments for the student



