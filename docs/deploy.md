# Deploy and teardown

Region ap-south-1 (Mumbai). The AWS CLI profile and account id are not in the code: copy `scripts/aws.env.example` to
`scripts/aws.env` (git-ignored) and set `IR_AWS_PROFILE` and `IR_AWS_ACCOUNT`. Both scripts use that profile (a shell `AWS_PROFILE`
is ignored) and stop if the caller is a different account (see docs/ai-notes.md item 11).

## Prerequisites
- AWS CLI v2 with the profile named in `scripts/aws.env`, `uv`, `zip`, `python3`, `make`.
- Model access to Claude Haiku 4.5 in Amazon Bedrock for the account.
- Once per account: the USD 10 budget, `bash scripts/create_budget.sh you@example.com`.

## Check offline first
    make install && make check          # lint, strict types, pinned deps, 128 tests with coverage, no AWS

## Deploy (one command, about 10 minutes)
    make deploy                         # same as: bash scripts/deploy.sh 2>&1 | tee evidence/deploy-run.txt

`scripts/deploy.sh` is safe to run again; it creates what is missing and updates the rest:
1. Checks the tools and that the profile points at the account in `IR_AWS_ACCOUNT`.
2. Creates the approver key `~/.ir_swarm_approver_key` (mode 600) if it does not exist.
3. Creates the S3 bucket `ir-swarm-artifacts-<account id>` (public access blocked, tagged `Project=P03-incident-response-swarm`).
4. Creates the role `IR_Swarm_RuntimeRole` and sets the inline policy `IR_Swarm_RuntimePolicy` (statements in decisions D16).
5. Builds `build/ir_swarm.zip` (`make package`: arm64 wheels for Python 3.12 plus the code and scenarios) and uploads it.
6. Creates the runtime `IR_Swarm_incident`, or updates it to a new version. The environment (model id, region, approver key,
   audit to stdout, timeouts, OpenTelemetry settings) is written to a private temp file, never to the repo.
7. Waits until the runtime is READY.
8. Turns on CloudWatch Transaction Search so traces reach AgentCore Observability (decisions D14).

A new deploy gets a new runtime id. The UI and the teardown find the runtime by its name, so nothing needs editing.

## Use it
    make ui                             # http://127.0.0.1:8765, Live mode

Or from the console: Bedrock AgentCore > Agents > `IR_Swarm_incident` > Test agent. Use one Session ID (33+ characters)
for the investigation and its approval, because proposals live in that session's memory (decisions D4).
Signed approval payload: `python scripts/sign_approval.py ~/.ir_swarm_approver_key alice <incident_id> <proposal_id>`.
Run one investigation at a time (model quota, decisions D12). Console walkthrough: `docs/demo-console.md`.

## Teardown (about 8 minutes)
    make destroy                        # same as: bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt

Deletes the runtime, role and policy, bucket, the runtime's log groups, and the Transaction Search log groups and policy,
then reverts the trace destination to X-Ray (`KEEP_TRANSACTION_SEARCH=1` skips that part). It ends with a search for anything
left and prints `TEARDOWN COMPLETE` only if nothing is. Export audit lines from CloudWatch first if you need them.
The budget and the local approver key stay; delete the key with `rm ~/.ir_swarm_approver_key` if you will not redeploy.

## Tested
2026-12-17: `deploy.sh` from nothing to READY in 9 minutes, live scenario A complete with approvals (Bob rejected,
Alice executed once, repeat rejected), then `teardown.sh` to TEARDOWN COMPLETE (evidence/deploy-cycle-2026-12-17.txt).
