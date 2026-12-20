# C5 Evidence

Store genuine outputs with a short note explaining the command, environment and fault conditions.

Phase 1 monitoring and hardened Phase 2 simulated recovery are implemented. The simulated repair restores only IPv4 forward rule 10 and requires reply rule 11 to be present and correct. Live automatic recovery remains disabled.

- **Automated tests.** Capture the output of `python -m unittest discover -s recovery/tests -v`. These tests use simulated policy and probe history, temporary journals, separate processes for writer admission and interruption, and a loopback webhook.
- **Simulated end-to-end demo.** Capture `python -m recovery demo` and `python -m recovery demo --fail-verification`. Use the printed directory and journal ID with `python -m recovery status --directory PATH --journal-id ID` to record halt and pending-notification state. Audit and alert JSON Lines show simulated decisions and verification.
- **Phase 1 compatibility.** Capture the standalone Docker scrape results. These are simulated monitoring observations. A range of scraped values cannot establish a complete history of TCP probe outcomes between scrapes.
- **Curveball C4/Grafana integration.** Passed in the [saved guarded C4/C5 acceptance](../integration/readback-retry-run-03/README.md)
  and the [real-observation Grafana run](../curveball/run-11-live-grafana/README.md).
  They prove the research-health interlock, dual-stack Up/Down/Unknown metrics,
  and the corresponding alerts. They do not replace the scoped Phase 1A/1B
  lifecycle and history evidence above, nor claim a browser screenshot.
- **Overall C5/C2/C4 project integration.** Do not infer every C5/C6 acceptance
  gate from the Curveball runs; use the individual component evidence and
  retain the C6 live management/forwarding limitation documented in
  [C6 evidence](../c6/README.md).
