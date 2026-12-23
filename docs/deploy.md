# Deploy and teardown

Region ap-south-1 (Mumbai). The AWS CLI profile and account id are not in the code: copy `scripts/aws.env.example` to
`scripts/aws.env` (git-ignored) and set `IR_AWS_PROFILE` and `IR_AWS_ACCOUNT`. Both scripts use that profile (a shell `AWS_PROFILE`
is ignored) and stop if the caller is a different account (see docs/ai-notes.md item 11).

## Prerequisites
- AWS CLI v2 with the profile named in `scripts/aws.env`, `uv`, `zip`, `python3`, `make`.
- Model access to Claude Haiku 4.5 in Amazon Bedrock for the account.
- Once per account: the USD 10 budget, `bash scripts/create_budget.sh you@example.com`.
- Optional: `IR_ALERT_EMAIL=you@example.com` in `scripts/aws.env`, so the cost and limit alarms reach someone (confirm the subscription email).

## Check offline first
    make install && make check          # lint, strict types, pinned deps, 154 tests with coverage, no AWS

## Deploy (one command, about 10 minutes)
    make deploy                         # same as: bash scripts/deploy.sh 2>&1 | tee evidence/deploy-run.txt

`scripts/deploy.sh` is safe to run again; it creates what is missing and updates the rest:
1. Checks the tools and that the profile points at the account in `IR_AWS_ACCOUNT`.
2. Creates the approver key `~/.ir_swarm_approver_key` (mode 600) if it does not exist.
3. Creates the S3 bucket `ir-swarm-artifacts-<account id>` (public access blocked, tagged `Project=P03-incident-response-swarm`) and turns versioning on.
4. Stores the approver key in Secrets Manager (`IR_Swarm/approver-key`), so it is not in the runtime's environment (decision D19).
5. Builds `build/ir_swarm.zip` (`make package`: arm64 wheels for Python 3.12 plus the code and scenarios) and writes the runtime settings to a private temp file.
6. Creates the role `IR_Swarm_RuntimeRole` and sets the inline policy (statements in decisions D16). The model statement lists exactly the models in the settings; the role may read only the one secret.
7. Uploads the release to `releases/<git sha>[-dirty]-<time>/` (zip, `env.json` without secrets, later `manifest.json`) and creates the runtime, or updates it to a new version, pointing at that key (decision D25).
8. Waits until the runtime is READY.
9. Turns on CloudWatch Transaction Search so traces reach AgentCore Observability (decisions D14).
10. Sets 30-day log retention, creates the metric filters, the alert topic and the five alarms (decision D26).

A new deploy gets a new runtime id. The UI and the teardown find the runtime by its name, so nothing needs editing.

## Use it
    make ui                             # http://127.0.0.1:8765, Live mode

Or from the console: Bedrock AgentCore > Agents > `IR_Swarm_incident` > Test agent. Use one Session ID (33+ characters)
for the investigation and its approval, because proposals live in that session's memory (decisions D4).
Signed approval payload: `python scripts/sign_approval.py ~/.ir_swarm_approver_key alice <incident_id> <proposal_id>`.
Run one investigation at a time (model quota, decisions D12). Console walkthrough: `docs/demo-console.md`.

## Check a release: golden set
    make eval                           # four scenarios on the real model, about 5 minutes and USD 0.40; exit code 1 if any answer differs from expected.json

Run it after every deploy that changes a prompt, a limit or the model. When you change a prompt on purpose, `make test` fails on the golden snapshot until you run
`make golden-update` and review `git diff tests/golden/release.json` (decision D24).

## Roll back
    bash scripts/rollback.sh            # lists the stored releases
    bash scripts/rollback.sh <release id>   # redeploys one: its code, prompts, limits and model pin (about 5 minutes), then make eval

## Cost per successful outcome
    make cost AUDIT=audit/audit.jsonl                        # a local audit file
    make cost LOG_GROUP=/aws/bedrock-agentcore/runtimes/<runtime id>-DEFAULT   # last 7 days from CloudWatch (needs the profile from aws.env)

## Branch protection (done by hand on 2026-12-23, risk R4 in `docs/risk-register.md`)
The review and scan controls in `.github/` only block a merge when `main` is protected. This is the setting that was applied (repeat it on a new repo):

    gh api -X PUT repos/Chakravardhan-04/incident-response-swarm/branches/main/protection --input - <<'JSON'
    {"required_status_checks":{"strict":true,"contexts":["check","security"]},
     "enforce_admins":false,
     "required_pull_request_reviews":{"required_approving_review_count":1,"require_code_owner_reviews":true},
     "restrictions":null,"allow_force_pushes":false,"allow_deletions":false}
    JSON

With one maintainer the author cannot approve their own PR, so use a second reviewer, or keep `enforce_admins` false so an admin can merge after the checks pass.

## Teardown (about 8 minutes)
    make destroy                        # same as: bash scripts/teardown.sh 2>&1 | tee evidence/teardown-log.txt

Deletes the runtime, role and policy, the alarms, the alert topic and the approver secret, the bucket (every object version), the runtime's log groups, and the Transaction Search log groups and policy,
then reverts the trace destination to X-Ray (`KEEP_TRANSACTION_SEARCH=1` skips that part). It ends with a search for anything
left and prints `TEARDOWN COMPLETE` only if nothing is. Export audit lines from CloudWatch first if you need them.
The budget and the local approver key file stay; delete the key with `rm ~/.ir_swarm_approver_key` if you will not redeploy.

## Tested
2026-12-17: `deploy.sh` from nothing to READY in 9 minutes, live scenario A complete with approvals (Bob rejected,
Alice executed once, repeat rejected), then `teardown.sh` to TEARDOWN COMPLETE (evidence/deploy-cycle-2026-12-17.txt).

2026-12-23: `deploy.sh` (rewritten for versioned releases, Secrets Manager, alarms) updated the runtime to version 2, the live golden set matched 4/4,
the signed-approval smoke test passed (spoof rejected, signed approval executed once, repeat rejected), and a rollback drill redeployed the stored release as version 3
(evidence/deploy-run.txt, eval-20261223T050328Z.json, smoke-live-2026-12-23.txt, rollback-drill-2026-12-23.txt). The teardown changes (versioned bucket, alarms, secret) have **not** been run.
