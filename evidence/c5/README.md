# C5 Evidence

Store genuine outputs with a short note explaining the command, environment and fault conditions.

Phase 1 monitoring and hardened Phase 2 simulated recovery are implemented. The simulated repair restores only IPv4 forward rule 10 and requires reply rule 11 to be present and correct. Live automatic recovery remains disabled.

- **Automated tests.** Capture the output of `python -m unittest discover -s recovery/tests -v`. These tests use simulated policy and probe history, temporary journals, separate processes for writer admission and interruption, and a loopback webhook.
- **Simulated end-to-end demo.** Capture `python -m recovery demo` and `python -m recovery demo --fail-verification`. Use the printed directory and journal ID with `python -m recovery status --directory PATH --journal-id ID` to record halt and pending-notification state. Audit and alert JSON Lines show simulated decisions and verification.
- **Phase 1 compatibility.** Capture the standalone Docker scrape results. These are simulated monitoring observations. A range of scraped values cannot establish a complete history of TCP probe outcomes between scrapes.
- **Live C2 and C4 integration.** Evidence remains pending. Confirm the A1 probe location, A2 target and complete probe history with C2, and verify the change contract with C4. Once integrated, collect policy readback, the C4 operation ID, and post-change TCP 8080, TCP 8081, IPv6 and tenant-isolation checks.
