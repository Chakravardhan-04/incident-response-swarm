# Decision log

Format: decision, options considered, choice, consequence. Requirement ids refer to `requirements.md`.

## D1. How request state reaches tools (design decision 1)
- Options: closure per request, `invocation_state`, tool context.
- Choice: closure per request. `IncidentContext.create()` builds a new scenario copy, evidence registry, report collector and
  counters for each `investigate` call, and `build_swarm()` builds new agents and tools around it. Nothing is module-level.
- Why: a tool can only see the registry it was built with, so state cannot leak between concurrent requests. Test:
  `test_concurrent_investigations_do_not_share_state`, `test_each_request_gets_its_own_registry`.
- Cost: the five agents are rebuilt per request. This is cheap because no model call happens at construction.

## D2. How the final answer is captured (design decision 2)
- Options: last agent text, or a `submit_report` tool.
- Choice: `submit_report(report: ReportSubmission)` on the planner only. The schema forbids extra fields, so the model cannot set
  `status` or resolution results. The code sets them.
- The tool only validates and keeps the report in memory. The proposal is stored by service code after the swarm ends
  (`ReportCollector.finalize`). Reason: the safety check says the swarm has no tool that changes state, so even the pending
  proposal is written outside the model's tools.
- R3.2: unresolved evidence ids are rejected once, then the report is accepted as `unverified` with no proposal.

## D3. How the approver role is decided (design decision 3)
- Options: Runtime inbound JWT claims (needs an identity provider such as Cognito), IAM caller identity (the Runtime does not pass the SigV4
  caller to the code), or a signed header/token.
- Choice for deployment: a signed approval token. `SignedTokenAuthenticator` grants the approver role only when the payload carries
  `approval_token = HMAC-SHA256(key, "approve:<actor_id>:<incident_id>:<proposal_id>")`. The key is in the runtime environment
  (`INCIDENT_APPROVER_KEY`); only the approver client holds it (`scripts/sign_approval.py`). The role is checked in `ApprovalService.approve`, outside the model.
- Why: it is the only option that works on this runtime without new infrastructure. A token is bound to one actor and one proposal, so it cannot
  be reused for another proposal or by another actor; single use is still enforced by the proposal state.
- Local runs and tests without a key use `AllowlistAuthenticator` (`INCIDENT_APPROVERS`), which trusts `actor_id`. When the key is set the allowlist is not used.
- A deployed runtime sets `INCIDENT_REQUIRE_SIGNED_APPROVALS=1` (`scripts/deploy.sh` does). With that flag the service refuses to start without a key, so the claimed-actor allowlist can never be active there by mistake.
- Limits: anyone with invoke permission on the runtime and the key is an approver; the key is a shared secret, not a per-user credential.
  The env var is visible to whoever can call `get-agent-runtime`. Production would use inbound JWT auth or Secrets Manager. Tests: `tests/test_identity.py`.
  Live proof: evidence/smoke-test.txt step 5 (spoofed id, misbound token, other incident all `not_authorised`).

## D4. Proposal store (design section 10)
- Choice: in-memory store behind the `ProposalStore` protocol. This is allowed by section 1a only if the same Runtime session serves
  `investigate` and `approve`. Limit: a restart or a different session loses pending proposals, and the approve call then fails with `unknown_proposal`.
  Swap point: implement `ProposalStore` against a persistent store.

## D5. Which tool calls count toward the 20-call cap
- Every tool call except `handoff_to_agent` counts, including `submit_report`. Handoffs have their own cap (8). This also bounds
  steering retry loops on `submit_report`. Calls over the cap are cancelled, `limit_reached` fires once, and no further node starts.

## D6. Handoff cap vs iteration cap
- Strands compares both `max_handoffs` and `max_iterations` against the same value (`len(node_history)`), so with defaults 8 and 12
  the handoff cap always fires first. The iteration cap is still configured and is tested with `max_handoffs=20, max_iterations=5`.

## D7. Naming the limit that stopped a swarm
- Strands marks the swarm `FAILED` without raising, and without a reason in the result. `classify_limit()` in `service.py` re-derives the
  name using the same order as Strands (handoffs, iterations, execution time, ping-pong), plus node time measured by a hook.

## D8. Oversized description
- Rejected before any model call with `invalid_request` instead of returning `incomplete`. It is a caller error, and no investigation exists to report.

## D9. A limit hit stores no proposal
- If any limit fired, the result is `incomplete` and no proposal is stored, even if a report was submitted before the limit.

## D10. Steering fails closed
- The stock `SteeringHandler` catches exceptions from `steer_before_tool` and lets the call proceed. `PlannerSteering` catches its own errors and returns `Guide`,
  which cancels the tool call. Tests: `test_fails_closed_*`.

## D11. Deviations from design.md
- Package `incident_swarm/` instead of flat files. Extra modules: `config`, `scenario`, `context` (per-request state), `events`, `authz`, `service`.
  `service.py` holds the logic so it runs offline. `entrypoint.py` only adapts it to AgentCore.
- Stretch items built: `get_topology` (B1), R5.2 target consistency (B2). Richer report schema (B3) is not built.
- Evidence ids are `<tool>:<fixture id>`, so one string carries the tool name and the id (R3.1).

## D12. Model throttling and timeouts when deployed
- Found live: four parallel investigations all ended `node_timeout`. Logs showed `ThrottlingException` on `ConverseStream` after the default 2 retries.
  The account quota for Claude Haiku 4.5 is 10 requests per minute, and one investigation makes about 15-25 model calls.
- Change: the Bedrock client uses adaptive retries with `INCIDENT_BEDROCK_MAX_ATTEMPTS` (default 8). `INCIDENT_NODE_TIMEOUT_S` and `INCIDENT_EXECUTION_TIMEOUT_S`
  override the limits (defaults unchanged: 30 s and 90 s) so a backed-off call is not cut off. Tests keep the defaults.
- Not solved by code: each Runtime session is its own container, so no in-process lock can share the quota across sessions. Real parallelism needs a quota increase.
- Result after the change (runtime v3, node timeout 120 s): four parallel investigations gave 1 complete and 3 `node_timeout`. Four runs need about 80 model calls,
  which is 8 minutes at 10 requests per minute. Quota `L-CCA5DF70` (Cross-region requests per minute, Claude Haiku 4.5) is adjustable; an increase is the fix for parallel use.
  Sequential use works (all four scenarios matched `expected.json` on runtime v2).

## D13. Prompt changes after live runs (scenario B)
- Found live (v3): B ended `max_tool_calls` twice. Agents made 5-9 parallel calls per turn, the log analyst searched for "error" and missed the
  `WARN worker pool saturated` lines, and steering then (correctly) blocked a report backed by metrics only.
- Change: shared rule of at most 4 tool calls per turn in one batch, look at dependencies instead of repeating checks; log analyst searches by level
  ("warn", "error"); planner hands off once with a named target and prefers `scale_service` for resource exhaustion.
- Rejected option: raising the 20-call cap. It is a requirement default (R6), and the cap did its job.
- Result: B complete with `scale_service inventory` on v5 and v7. Prompts only steer; every rule that matters is still in code.

## D14. Observability
- Found: the v3 package had the OpenTelemetry SDK but not `aws-opentelemetry-distro`, so no spans left the runtime, and Transaction Search was off.
- Change: `aws-opentelemetry-distro` in requirements.txt, the runtime started through `opentelemetry-instrument`, and env vars
  `AGENT_OBSERVABILITY_ENABLED=true`, `OTEL_PYTHON_DISTRO=aws_distro`, `OTEL_PYTHON_CONFIGURATOR=aws_configurator`. Transaction Search
  enabled for the account (logs resource policy `IR_Swarm_TransactionSearch`, X-Ray destination CloudWatchLogs). Spans land in `aws/spans`.
- Strands emits `invoke_swarm > invoke_agent <name> > execute_tool <name>`, so the handoff chain is visible per trace (evidence/trace-*.txt).

## D15. Deployed audit log
- Problem: the audit file lives in the session container (`/tmp/audit.jsonl`) and is lost with it.
- Choice: `INCIDENT_AUDIT_STDOUT=1` also prints each line with prefix `AUDIT ` to stdout, which the Runtime ships to CloudWatch Logs. Still written by code
  (hook and approval service), never by the model. CloudWatch is append-only for the writer (the role has PutLogEvents, no delete).
- Handoff reasons are model text and quoted log lines live (for example a Java class name). The audit now stores `reason_chars` only;
  the stream event keeps the reason (R7.1). Test: `test_handoff_reason_quoting_telemetry_stays_out_of_the_audit`.

## D16. Execution role permissions (least privilege)
| Statement | Actions | Resource | Why |
|---|---|---|---|
| InvokeHaiku | bedrock:InvokeModel, InvokeModelWithResponseStream | the Haiku 4.5 inference profile and its foundation model in ap-south-1 and ap-south-2 | the India cross-region profile routes to both regions |
| Logs | logs:CreateLogGroup, CreateLogStream, PutLogEvents, DescribeLogStreams | /aws/bedrock-agentcore/runtimes/* in this account | runtime stdout and audit lines |
| Tracing | xray:PutTraceSegments, PutTelemetryRecords, GetSamplingRules, GetSamplingTargets | * | these X-Ray actions do not support resource-level permissions |
| Metrics | cloudwatch:PutMetricData | * with condition namespace = bedrock-agentcore | PutMetricData has no resource ARN; the condition limits the namespace |
No S3 permission: the role has none, and versions 1-7 deployed and ran, so the role is not needed to fetch the code zip. No `*` on `*`.
Trust policy: only bedrock-agentcore.amazonaws.com, limited by aws:SourceAccount and aws:SourceArn.

## D17. No prompts in logs
- Found: with the distro, the OpenTelemetry log exporter wrote full model conversations (prompts and tool output) to the `otel-rt-logs` stream.
- Change: `OTEL_LOGS_EXPORTER=none` on the runtime. After v7, that stream holds only EMF metrics; searches for fixture text and for the approver key
  in runtime logs and spans return 0 events (checked 2026-12-15). Events written before v7 stay until the log group is deleted at teardown.
