# Architecture (as built)

What is deployed today: runtime `IR_Swarm_incident`, version 7, region ap-south-1 (Mumbai).
`design.md` section 2 is the assignment's reference design. This file shows what was built, with the AWS services and guardrails.
Every diagram is Mermaid: GitHub draws it, and VS Code shows it with Ctrl+Shift+V.

## 1. AWS architecture

```mermaid
flowchart LR
  subgraph Clients["Clients (your laptop)"]
    UI["Demo UI<br/>ui/server.py"]
    CLI["make eval / AWS CLI"]
  end

  subgraph AWS["AWS account, ap-south-1"]
    subgraph RT["Bedrock AgentCore Runtime: IR_Swarm_incident"]
      EP["entrypoint.py"]
      SVC["service.py<br/>validate and route"]
      SW["Strands Swarm<br/>5 agents"]
      APP["proposals.py<br/>approval"]
      EP --> SVC
      SVC -->|investigate| SW
      SVC -->|approve| APP
    end
    BR["Amazon Bedrock<br/>Claude Haiku 4.5"]
    SM["Secrets Manager<br/>IR_Swarm/approver-key"]
    S3["S3, versioned<br/>releases: code zip and settings"]
    CWL["CloudWatch Logs<br/>audit lines, 30 days"]
    XR["X-Ray traces<br/>aws/spans"]
    MF["Metric filters<br/>cost, tokens, limits"]
    AL["5 CloudWatch alarms"]
    SNS["SNS topic<br/>IR_Swarm_Alerts"]
    IAM["IAM role<br/>IR_Swarm_RuntimeRole"]
    BUD["AWS Budgets<br/>USD 10 per month"]
  end

  UI -->|invoke-agent-runtime| EP
  CLI -->|invoke-agent-runtime| EP
  SW -->|model calls| BR
  SVC -->|read key at start| SM
  S3 -->|code at deploy| RT
  RT -->|stdout| CWL
  RT -->|spans| XR
  CWL --> MF --> AL --> SNS
  IAM -. permissions .- RT
```

| Service | Job here |
|---|---|
| AgentCore Runtime | Hosts the code, streams events back, one isolated container per session |
| Amazon Bedrock | Claude Haiku 4.5 is the brain of all five agents |
| Secrets Manager | Holds the approver key; the runtime only knows the secret's name |
| S3 (versioned) | One folder per release (zip, settings, manifest) for rollback |
| CloudWatch Logs | Audit lines written by code, kept 30 days |
| X-Ray traces | One trace per investigation: agent turns and tool calls |
| Metric filters, alarms, SNS | Turn audit lines into cost and limit metrics and alert on them |
| IAM role | Allows only: call Haiku, read one secret, write logs, traces and metrics |
| AWS Budgets | Monthly safety net with alerts at 50, 80, 100 % and 100 % forecast |

## 2. One investigation, from input to output

```mermaid
flowchart TD
  IN["Request: investigate<br/>actor, scenario, service, description"] --> V{"parse_request<br/>service.py 64"}
  V -->|bad input| ERR["error event, no AI call"]
  V -->|ok| CTX["New case file<br/>context.py 48"]
  CTX --> SWM["Build swarm<br/>swarm_factory.py 33"]
  SWM --> T["triage<br/>get_topology"]
  T -->|handoff| SPEC

  subgraph SPEC["Specialists: the agents choose the order"]
    LA["log_analyst<br/>search_logs"]
    MA["metrics_analyst<br/>get_metric"]
    DR["deployment_reviewer<br/>list_deployments"]
  end

  SPEC -->|handoff| PL["remediation_planner<br/>submit_report"]
  PL -->|"hand back once, limits.py 105"| SPEC
  PL --> ST{"Steering, steering.py 41<br/>2 sources, hard signal, target"}
  ST -->|blocked| PL
  ST -->|ok| RC{"Report checks, report.py 83<br/>schema, real ids, proposal rules"}
  RC -->|"rejected, fix it"| PL
  RC -->|accepted| FIN["Swarm ends"]
  FIN --> STORE["Store proposal as pending, 15 min<br/>service.py 219"]
  STORE --> OUT["final event<br/>status, report, path, tokens, cost"]

  LIM["Limits stop the run at any point:<br/>8 handoffs, 20 tool calls, 4 per turn,<br/>150k tokens, timeouts, ping-pong"] -.-> OUT2["final: incomplete,<br/>limit name, fallback hint, no proposal"]
```

Guardrails along the way:
- Tools only read, cap their output, and wrap it as untrusted data (`telemetry_tools.py`).
- Every returned item gets an evidence id in a per-request registry (`evidence.py`).
- The audit hook writes one line per tool call and handoff, without raw text (`audit.py`).

## 3. Approval (a separate request)

```mermaid
sequenceDiagram
  participant A as Approver
  participant S as service.py
  participant Z as authz.py
  participant P as proposals.py
  participant L as Audit log
  A->>S: approve: actor, incident, proposal, decision, token
  S->>Z: check HMAC token for actor, incident and proposal
  Z-->>S: approver role, or none
  S->>P: approve
  P->>P: approver? known? same incident? still pending? not expired?
  P->>P: check the action rules again
  P->>P: mark executed and simulate, once, under a lock
  P->>L: approval line for every outcome
  P-->>A: executed, or rejected with the reason
```

The swarm can only propose. Nothing runs without this second call from a person who holds the key, and even then the action is simulated.
