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
- Choice for local work: an `Authenticator` interface. `AllowlistAuthenticator` reads `INCIDENT_APPROVERS` and is for local runs and tests only,
  because it trusts the `actor_id` in the payload. The role is checked in `ApprovalService.approve`, outside the model.
- Open: the deployed mechanism (AgentCore inbound JWT claims, IAM caller identity, or a signed header) is chosen when the AWS account is confirmed.
  A deployed runtime must take the actor id and role from verified claims, not from the payload.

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
