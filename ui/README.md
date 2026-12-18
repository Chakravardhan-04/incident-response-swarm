# Demo UI

A one-page local web app to show the project. No extra packages: Python's built-in web server and boto3 from `requirements.txt`.

## Start
    cd P03-incident-response-swarm
    source .venv/bin/activate
    python ui/server.py
Open http://127.0.0.1:8765. The first line printed must say `(OK)` after your account id. Stop with Ctrl+C.

## Use
1. Pick an incident card (A, B, C or D).
2. Choose **Live (AWS)** to run the real swarm on AgentCore (40-130 s, a few cents) or **Replay (saved)** to play a run recorded on 2026-12-15 (instant, no AWS).
3. Click **Investigate**. The agent boxes light up as work is handed off; the stream lists every handoff, tool call, the proposal and limits.
4. When it finishes, the report shows the summary, root cause, ranked hypotheses and cited evidence.
5. If there is a proposal (live mode), try the approval buttons:
   | Button | Expected |
   |---|---|
   | Bob approves | rejected, not_authorised (no approver code) |
   | Mallory uses Alice's code | rejected, not_authorised (code is bound to Alice) |
   | Alice approves from another session | rejected, unknown_proposal (proposal lives in its own session) |
   | Alice approves | executed once, simulated |
   | Alice approves / rejects again | rejected, already_used |
   Approve within 15 minutes of the investigation.

## How it works
- `ui/server.py` calls `invoke-agent-runtime` with a fresh session id per investigation and remembers it, so approvals reach the same session.
- The approver key is read from `~/.ir_swarm_approver_key` on the server side. The browser only sees `<signed for alice>`.
- Listens on 127.0.0.1 only. Inputs are checked against fixed lists before any AWS call. Page text is inserted as text, not HTML,
  so a hostile log line cannot inject markup.
- Settings (environment or `scripts/aws.env`): `IR_AWS_PROFILE` and `IR_AWS_ACCOUNT` (both needed for Live; without them only Replay works), `IR_AWS_REGION`, `IR_RUNTIME_ARN`, `IR_APPROVER_KEY_FILE`, `IR_UI_PORT`.
  The shell's `AWS_PROFILE` is ignored on purpose so the UI cannot quietly use another account.
- After teardown only Replay works.
