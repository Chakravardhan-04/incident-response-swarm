## What changes and why


## Who wrote it
- [ ] Written or changed by an AI assistant (tick if any part is). A human has read every changed line.

## Checks (CI runs the tools; you confirm the rest)
- [ ] `make check` is green (lint, types, tests, coverage 95 %), and the CI `security` job is green (secrets, dependencies, bandit).
- [ ] No secret, key, account id or personal address is in the diff.
- [ ] No new dependency, or it is pinned in `uv.lock` and `requirements.txt` and I looked at why it is needed.

## Sensitive areas (see `.github/CODEOWNERS`): tick what this change touches
- [ ] Approval, identity or proposal rules (`authz.py`, `proposals.py`, `steering.py`): a rule that is enforced in code is still enforced in code, not moved into a prompt.
- [ ] Limits, timeouts, retries, token budget or fallback (`limits.py`, `config.py`, `swarm_factory.py`, `fallback.py`): a **regression test** covers the changed behaviour (name it here: ).
- [ ] Prompts or the model pin (`agents.py`, `INCIDENT_MODEL_ID`): `make golden-update` was run, the diff of `tests/golden/release.json` is reviewed, and `make eval` on AWS matches the golden answers (paste the result).
- [ ] AWS permissions, deploy or teardown scripts: the IAM policy still has no write action on customer resources and no `*` on `*`.
- [ ] Untrusted text (logs, descriptions, tool output): still inside the nonce or `<untrusted-data>` blocks and never part of an instruction.

## Rollback
How to undo this if it misbehaves after deploy (for example `bash scripts/rollback.sh <release id>`):
