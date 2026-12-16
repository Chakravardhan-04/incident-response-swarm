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
Cost Explorer for 2026-12-01..2026-12-15 shows $0.00 net unblended cost for the account on every day (checked 2026-12-15).
Either credits cover the usage or billing lags by up to 24 h. Re-check the day after teardown and record it in
evidence/cost-next-day.png.

## Budget
The account has one budget, P08-agent-quality-gate ($3, 4 alerts), which belongs to another project. No $10 budget for P03 exists.
Create one (see docs/deploy.md section 0); it will be dated after the first deploy.
