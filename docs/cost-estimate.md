# Cost estimate and actuals

Written 2026-12-15, after the first deploy (2026-12-09). The scoring sheet asks for this before deploying; it was not written then.

## Prices used (ap-south-1, on-demand, USD)
- Claude Haiku 4.5: about $1 per million input tokens and $5 per million output tokens. Check the Bedrock pricing page for the India profile.
- AgentCore Runtime: billed per vCPU-second and GB-second while a session is active, not for idle time. Order of cents for this project.
- CloudWatch Logs ingestion about $0.5-0.7 per GB, X-Ray spans through Transaction Search: free tier covers 1% indexing; volume here is a few MB.
- S3: one 42 MB object, under $0.01 per month.

## Estimate
One investigation: 4-8 agent turns, 11-22 model calls, worst case bounded by the caps (8 handoffs, 20 tool calls).
Measured on v7 from span attributes (gen_ai.usage.*):

| Scenario | Model calls | Input tokens | Output tokens | Model cost |
|---|---|---|---|---|
| A | 16 | 49,214 | 6,067 | $0.080 |
| B | 16 | 41,566 | 5,422 | $0.069 |
| C | 11 | 26,263 | 3,766 | $0.045 |
| D (limit) | 22 | 104,954 | 10,993 | $0.160 |

Worst case per investigation is about $0.20 (D shows the cap path). Whole project, about 40 investigations across
development and smoke runs: about $4 in model cost, plus well under $1 for Runtime, logs and S3. Estimate: under $5, budget $10.

## Actual
Same-day check after teardown (Cost Explorer, 2026-12-01..2026-12-16, the project account):
- Daily unblended and net cost: $0.00 every day.
- By service for the month: AgentCore $0.0004, ECS $0.0007, data transfer -$0.0010. No Bedrock model line yet.
- The AgentCore console estimated $0.52 token cost for the last 24 h on 2026-12-16, in line with the estimate below $5.
  Model usage has not reached Cost Explorer yet (billing delay, or covered by credits).
Next-day check (2026-12-17, evidence/cost-next-day.txt): about **$3.64** of usage on the three P03 days (Haiku $3.10,
AgentCore $0.28, CloudWatch $0.21, other $0.04), against the estimate of under $5. Credits covered it, so the net charge is $0.00.

## Budget
`P03-incident-response-swarm`: USD 10 monthly, alerts at 50/80/100 % actual and 100 % forecast (evidence/budget-proof.txt).
Created 2026-12-16, after the first deploy on 2026-12-09, so the "budget before first deploy" item is not met.
The account's other budget, P08-agent-quality-gate, belongs to another project.

## Update 2026-12-23: measured on the live runtime (version 2, from the `investigation_finished` audit lines)

| Scenario | Model calls | Total tokens | Estimated cost |
|---|---|---|---|
| A (eval) | 14 | 41,592 | $0.061 |
| B (eval) | 20 | 65,658 | $0.095 |
| C (eval) | 17 | 54,830 | $0.081 |
| D (eval, hit `max_tool_calls`) | 24 | 92,860 | $0.133 |
| A (smoke runs, 3) | 15 to 17 | 51,175 to 56,863 | $0.074 to $0.085 |

Prices are the configured USD 1 and USD 5 per million input and output tokens. One `make eval` costs about USD 0.37. The worst run is 92,860 tokens against the 150,000 budget.
The live eval, smoke runs and rollback check of this day used 8 investigations, roughly USD 0.70 of model cost.

Tokens by agent over those runs: planner 39 %, log analyst 19 %, metrics analyst 18 %, deployment reviewer 14 %, triage 10 %.

New running costs (ap-south-1 list prices, check before relying on them): Secrets Manager secret about USD 0.40 a month; 5 alarms and 6 metric-filter metrics fall inside the CloudWatch free tier
(10 alarms, 10 custom metrics) only if the account has not used it, otherwise about USD 2 a month; SNS and S3 versions are cents. Log retention of 30 days keeps log storage at a few cents.
