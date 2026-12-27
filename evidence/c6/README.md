# C6 Evidence

Keep actual outputs with the command, platform and test conditions. Use generated dummy tokens and exclude headers, credentials and environment dumps.

The implemented service validates intent through C1 after authenticating the request on host loopback. C4 network-changing operations are unavailable.

- **Local and mocked coverage.** Capture `python -B -m unittest discover -s security/tests -v`. The suite checks authentication, IPv4 and IPv6 loopback binding, allowlists, malformed and out-of-scope requests, invalid paths, redaction, audit failure and the absent C4 adapter.
- **Real C1 validation.** Repeat the suite with PyYAML and `yanglint` installed. The HTTP integration test checks baseline acceptance and invalid intent rejection through the unchanged C1 validator. Record the separate C1 schema, intent, fixture and fingerprint results.
- **Local HTTP demonstration.** Capture startup and shutdown, redacted audit events and response codes. Loopback listener and HTTP results provide local evidence. The documented SSH forward still needs deployment and testing on the approved host.
- **Live C2 and C4 evidence.** Recorded in Phase 5. Unauthorized and spoofed origins were rejected with no C4 writes, and live credentials were never logged. The lab started with no network and no host ports, and all seven tenant loopbacks refused C4. The SSH forward was not run because no approved SSH endpoint was supplied. [Phase 5 acceptance](../integration/phase5-run-01/acceptance.md) · [Isolation](../integration/phase5-run-01/isolation.txt)

## Local verification results

| Check | Environment and observed result |
| --- | --- |
| `python -B -m unittest discover -s security/tests -q` | Linux Python 3.12, PyYAML 6.0.2 and yanglint 3.12.2 in an isolated Docker container with networking disabled and the checkout mounted read-only. **22 passed**, including real C1 validation, symlink escape refusal and both loopback families. |
| Same C6 test command | Windows Python 3.13. **20 passed, 2 skipped**. The native environment lacked yanglint and permission to create test symlinks. Both cases ran on Linux. |
| `pyang --strict yang/teras-hub.yang` and `python3 automation/validate.py intent/teras-hub.yaml` | Linux verification container. The schema and canonical intent passed. |
| Existing `tests/run_c1_tests.sh` | Linux verification container. **1 valid fixture accepted, 37 invalid fixtures rejected, and all 4 fingerprint checks passed.** The Windows checkout used CRLF, so the original script was read with normalized line endings in memory and passed to `sh -c` with `tests/run_c1_tests.sh` as its script name. The checkout was untouched. |
| `python -B -m security --bind ADDRESS --port 0 --audit-log PATH` | Separate Linux CLI runs on `127.0.0.1` and `::1`, using generated dummy tokens. Each returned **401** for missing and wrong credentials, **200** for the baseline, **422** for the invalid fixture, and **501** for apply. SIGTERM stopped each process and recorded shutdown. The dummy token was absent from responses, process output and audit records. |
