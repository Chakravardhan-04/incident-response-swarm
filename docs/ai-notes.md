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
