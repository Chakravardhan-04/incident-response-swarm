# AI notes: mistakes and checks

Written while building with an AI assistant. Each entry says what went wrong or was assumed, how it was caught, and what changed.
Re-run the named test yourself before the viva.

1. **Steering that fails open.** The design says steering must block when it raises. Reading the Strands 1.69 source
   (`vended_plugins/steering/core/handler.py`) showed the base class catches exceptions from `steer_before_tool` and lets the tool run.
   Subclassing alone would have violated R5.3. Fix: `PlannerSteering` catches everything and returns `Guide`. Tests: `tests/test_steering.py::test_fails_closed_*`.
2. **A tool that wrote state.** The first design let `submit_report` create the stored proposal. That is a state-changing tool, which the safety
   checklist forbids. Fix: the tool validates only, and `ReportCollector.finalize` is called by service code after the run.
3. **Limits do not raise.** I assumed a limit raises an exception with a reason. Strands sets status `FAILED` and logs the reason at debug level only.
   Fix: `classify_limit()`. I also found that `max_handoffs` and `max_iterations` compare the same counter, so the 12-iteration default never fires first.
4. **Setup errors leaked.** A test with a model factory that raises showed `build_swarm` was outside the error handling, so the exception text
   would reach the caller. Fix: wrapped, with a generic `internal_error` message. Test: `test_internal_failures_do_not_leak_details`.
5. **Spoofable identity.** The payload carries `actor_id`, and a local allowlist trusts it. Fine for tests, unsafe when deployed. Recorded in D3, and the
   deployed mechanism is still open.
6. **Mutation check.** I broke six rules on purpose (fail-open steering, no single-use check, no regeneration, no tool cap, no ping-pong window, no audit hook).
   Each made tests fail, then I restored the code. Without this, passing tests would not prove the tests check anything.
7. **Green offline, red live.** Scenario B passed with the scripted model but hit the 20-call cap twice on the live model. The event stream
   showed why: 9 parallel metric calls in one turn, and log searches for "error" that missed WARN lines. Fixed in prompts (D13), not by raising the cap.
8. **"Observability is on" was assumed.** The runtime used `opentelemetry-instrument`, but the package lacked the AWS distro, so no spans existed.
   Caught by looking for `aws/spans` and finding nothing (D14).
9. **Turning tracing on leaked prompts.** The distro's log exporter wrote full conversations to CloudWatch. Caught by searching the log group for fixture
   text; fixed with `OTEL_LOGS_EXPORTER=none` and re-checked (D17). Same search found model handoff reasons quoting log lines in the audit (D15).
10. **Payload identity was trusted when deployed.** Replaced by a signed token and proved live with a spoofed `actor_id` (D3).
11. **Teardown aimed at the wrong account.** `teardown.sh` kept the shell's `AWS_PROFILE`, which pointed at another account (582377793320).
    Every call there failed (access denied or not found), so nothing was deleted, but the script reported "runtime gone" because it read
    "access denied" as "deleted". Same root cause as the UI bug. Fix: the script now uses its own `IR_AWS_PROFILE`, aborts unless the caller
    is the configured account (`IR_AWS_ACCOUNT`), and treats only "not found" as deleted. Re-run: TEARDOWN COMPLETE. Lesson: verify the target account before any delete.
