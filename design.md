# P03 Incident-response swarm: design

Reference design; deviations go in `docs/decisions.md`.

## 1. Overview

A Strands `Swarm` of five agents with read-only tools. Control flow is decided by the agents through the automatic `handoff_to_agent` tool; code supplies the guard rails: limits, steering, audit hook and a separate approval service.

## 2. Architecture

```mermaid
flowchart LR
  U[On-call client] -->|investigate| EP
  A[Approver client] -->|approve| EP
  subgraph RT [AgentCore Runtime]
    EP[Entrypoint: validate, route] --> INV[Investigation service]
    EP --> APP[Approval service]
    INV --> SW[Swarm]
    SW --> T[triage]
    SW --> L[log_analyst]
    SW --> M[metrics_analyst]
    SW --> D[deployment_reviewer]
    SW --> P[remediation_planner]
    L & M & D & T --> TOOLS[(Scenario fixtures via read-only tools)]
    SW --- AUD[Audit hook -> JSON lines]
    P --> STORE[(Proposal store)]
    APP --> STORE
    APP --> ACT[Simulated actions]
  end
  RT -.traces.-> OBS[AgentCore Observability]
```

## 3. Components

| Component | Responsibility | Strands feature | Req |
|---|---|---|---|
| `entrypoint.py` | Payload schema, route `investigate` vs `approve`, stream events | `BedrockAgentCoreApp` | R7, R8 |
| `agents.py` | Five agents with names, descriptions (used by others to choose handoffs), prompts | `Agent(name, description)` | R1 |
| `swarm_factory.py` | Build `Swarm` with limits from config; `Swarm.stream_async(task)` exists for streaming events (verified on 1.69) | `Swarm(..., max_handoffs, max_iterations, execution_timeout, node_timeout, repetitive_handoff_*)` | R6 |
| `telemetry_tools.py` | The four read-only tools over fixtures, bounds, validation, evidence ids | `@tool` | R2 |
| `evidence.py` | Registry of everything tools returned (`evidence_id`); resolver for reports | plain Python | R3 |
| `report.py` | Schema, parse, verify references, one regeneration | pydantic | R3 |
| `steering.py` | Evidence-sufficiency and target-consistency rules for the planner | `SteeringHandler` | R5 |
| `audit.py` | Hook provider writing JSON lines for tool calls, handoffs | `HookProvider` | R7 |
| `proposals.py` | Store, expiry, single use, authorisation checks, action simulation | plain Python | R4 |
| `limits.py` | Tool-call and size caps | hook | R6 |

## 4. Data models

```text
Evidence  {evidence_id, source: logs|metrics|deployments, ref, summary}
Report    {summary, timeline[], hypotheses[{text, confidence}], root_cause, evidence_ids[], proposal?, status: complete|incomplete|unverified}
Proposal  {proposal_id, incident_id, actor_id, action, target, params, evidence_ids[], risk, status, expires_at}
Event     {type, ts, from?, to?, reason?, tool?, duration_ms?, evidence_id?}
```

## 5. Key flows

1. `investigate` -> validate -> load scenario -> run swarm; a callback/stream adapter maps swarm events to `Event`s.
2. Tools record evidence ids; the planner's final answer must cite them; `report.py` checks each id exists in the evidence registry of **this** run.
3. Planner finishes -> proposal stored with `pending` -> `final` event.
4. `approve` -> authorise -> validate state and parameters again (never trust the stored proposal blindly) -> simulate action -> audit.

**Design decisions for the student:**
1. How to pass `incident_id`, scenario and evidence registry to tools (closure per request, `invocation_state`, or tool context). Pick the one that cannot leak between requests.
2. How the final answer is captured (last agent result vs. a dedicated `submit_report` tool the planner must call). A tool with a schema is easier to validate.
3. How the approver role is decided (Runtime inbound auth claims, IAM caller identity, or a signed header).

## 6. Error handling

- Limit hit -> partial `Report(status="incomplete")`, event `limit_reached` with the limit name.
- Swarm node failure -> record, continue if another specialist can proceed; otherwise `error`.
- Unknown scenario/service -> 400-style error before any model call.
- Steering exceptions fail closed (R5.3).

## 7. Security

Read-only tools by construction (no write code path). Approval is outside the model. Fixtures are untrusted text: tool results are wrapped and capped; planner prompt states that tool text is data. IAM role: Bedrock invoke, logs. No other AWS permissions are needed because the simulation is local.

## 8. Observability

Trace the swarm so each agent turn is a span; attributes: agent name, handoff reason, tool name, evidence count. Audit log lines carry `request_id` and `incident_id`.

## 9. Testing strategy

- Scripted models give each agent a fixed behaviour (handoff or answer) so paths are deterministic. Tests: path per scenario, ping-pong stop, each limit, evidence resolution failure, steering block and recovery, steering exception, injection scenario, proposal state machine (expired, reused, wrong incident), approver vs non-approver, audit log completeness (every tool call has a line).
- Deployed smoke: demo script with live model, assert on structure not wording (path contains the expected specialists, evidence ids resolve, proposal action in the expected set).

## 10. Deployment on AgentCore

Streaming entrypoint on Runtime. Keep the proposal store in process memory only if the same session serves both calls; otherwise persist (decision: AgentCore Memory event, small table, or a signed proposal token the approver returns). Note Runtime sessions are isolated; do not assume two sessions share memory.

## 11. Cost model

Swarm calls are bounded by `max_iterations`; each specialist may call several tools and each tool result is re-sent on later model calls. Worst case = iterations x (system prompt + accumulated context) tokens. Limit tool output size to keep this flat.

## 12. Risks

| Risk | Mitigation |
|---|---|
| Ping-pong | handoff detection, `max_handoffs`; test with always-handoff scripted agents |
| Fabricated evidence | registry check in code |
| Approval bypass via prompt | two-phase design, outside the model |
| Interrupt state lost between calls | do not depend on paused swarm state |
