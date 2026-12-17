# Demo with the AWS console

Account 705229834629, region ap-south-1 (Mumbai). Sign in with the `team-a-705` account and check the region at the top right.
The console shows what the runtime did. You still start a scenario from a terminal (docs/deploy.md section 4), then switch to the console.
Console page paths below are menu names; the URL fragments can change, so use the search bar if a link fails.

## Before the demo (2 minutes)
1. Runtime is READY: Bedrock AgentCore > Agent runtimes > `IR_Swarm_incident` shows version 7, status Ready.
2. Run one investigation from the terminal so the console has a fresh trace (takes 40-100 s). Note the session id.
3. Wait about 1 minute. Spans reach CloudWatch with a short delay.

## Screen 1: the handoff chain (CloudWatch > GenAI Observability)
Menu: CloudWatch > Application Signals / GenAI Observability > Bedrock AgentCore > Agents > `IR_Swarm_incident`.
- Open Traces (or Sessions, then pick your session id), then open the latest trace.
- Say: one request is one trace. The span `invoke_swarm` contains one `invoke_agent <name>` span per agent turn, for example
  triage > metrics_analyst > log_analyst > deployment_reviewer > remediation_planner. Under each agent are `execute_tool` spans
  (`get_metric`, `search_logs`, `list_deployments`, `submit_report`) and the model `chat` calls.
- Point at: the order of agents (the agents chose it, not the code), the time per agent, tokens per agent, and that
  `submit_report` is the last tool call.
- Saved copy for comparison: evidence/trace-success.txt (success) and evidence/trace-limited.txt (stopped by `max_handoffs`).

## Screen 2: the audit trail (CloudWatch > Logs Insights)
Select the log group `/aws/bedrock-agentcore/runtimes/IR_Swarm_incident-<id>-DEFAULT` (the id changes per deploy), time range "last 1 hour", run these.
Both were tested against the live log group.

Every kind of audit event (shows tool calls, handoffs, proposals, approvals):

    fields @message
    | filter @message like /AUDIT/
    | parse @message /"type":"(?<etype>[a-z_]+)"/
    | stats count() as n by etype
    | sort n desc

Who tried to approve, and what happened:

    fields @message
    | filter @message like /"type":"approval"/
    | parse @message /"ts":"(?<ts>[^"]+)".*"actor_id":"(?<actor>[^"]+)".*"outcome":"(?<outcome>[^"]+)"/
    | sort ts desc
    | limit 10
    | display ts, actor, outcome

Say: the audit lines are written by code, not by the AI. Rejected approvals (bob, mallory, alice without a token) are logged next to
the one `executed` line. Raw log text is not stored (decisions D15).

## Screen 3: time per agent (Logs Insights on `aws/spans`)
Select log group `aws/spans`, run:

    fields name, durationNano/1000000 as ms
    | filter name like /invoke_agent/
    | stats count() as runs, avg(ms) as avg_ms by name
    | sort runs desc

Say: each specialist takes about 10-15 s per turn; this is where the 40-130 s total comes from.

## Screen 4: the permissions (IAM > Roles > `IR_Swarm_RuntimeRole`)
Open the inline policy `IR_Swarm_RuntimePolicy`. Say: it can call one model, write logs, traces and metrics. Nothing else
(decisions D16). It cannot touch other services, so even a bad prompt cannot reach them.

## Suggested order for a 5-minute demo
1. Terminal: start scenario A. Read the streamed events as they arrive (handoffs, evidence, proposal).
2. Terminal: approve as `bob` (rejected), then with a valid token (executed), then again (already used).
3. Console screen 1: the trace of that same run.
4. Console screen 2: the approval query, which shows the same three attempts.
5. Optional: scenario D, which ends `incomplete` with no proposal, and its trace in screen 1.

## If something is missing
- No traces: wait 2 minutes, check the time range, and check that Transaction Search is on (X-Ray settings: destination CloudWatch Logs).
- No audit lines: the runtime needs `INCIDENT_AUDIT_STDOUT=1` (set on version 7).
- Runtime already torn down: everything above is gone; use the saved evidence/ files instead.
