# C5 Evidence

Store genuine outputs with a short note explaining the command, environment and fault conditions.

- **Automated tests.** Capture the output of `python -m unittest discover -s recovery/tests -v`. These tests use simulated policy and probe history, temporary journals, separate processes for writer admission and interruption, and a loopback webhook.
- **Simulated end-to-end demo.** Capture `python -m recovery demo` and `python -m recovery demo --fail-verification`. Use the printed directory and journal ID with `python -m recovery status --directory PATH --journal-id ID` to record halt and pending-notification state. Audit and alert JSON Lines show simulated decisions and verification.
- **Phase 1 compatibility.** Capture the standalone Docker scrape results. These are simulated monitoring observations. A range of scraped values cannot establish a complete history of TCP probe outcomes between scrapes.
- **Live C2 network.** Evidence remains pending. Capture the actual A1 probe location, target, fresh monitoring series, independently read policy and C4 operation ID, along with post-change TCP 8080, TCP 8081, IPv6 and tenant-isolation checks.
