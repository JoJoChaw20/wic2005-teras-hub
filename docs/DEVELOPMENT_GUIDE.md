# Development and Collaboration Guide

## Recommended tools

- GitHub: source control, Issues, Pull Requests and project tracking.
- VS Code: shared development environment.
- diagrams.net: final network topology and architecture diagrams.
- Excalidraw: live brainstorming and rough design sketches.
- Google Docs: collaborative report drafting and meeting notes.
- Google Sheets or GitHub Projects: task tracking and test matrix.

## Git workflow

1. Keep `main` as the integrated, working branch.
2. Create a branch for each task, for example:
   - `c2/topology-underlay`
   - `c3/failover-comparison`
   - `c1/yang-intent`
   - `c4/automation-pipeline`
   - `c5/metrics-recovery`
   - `c6/security-control`
3. Commit focused changes with clear messages.
4. Open a Pull Request and describe what changed, how to test it and any known limitations.
5. Ask at least one other member to review before merging.
6. Do not commit secrets, credentials, tokens, private keys, virtual environments, caches or generated temporary files.

## Suggested commit messages

- `docs: add initial architecture plan`
- `c2: add underlay topology`
- `c3: add traditional failover implementation`
- `c1: add initial YANG model`
- `c4: implement intent validation`
- `c5: add latency and packet-loss metrics`
- `c6: add tenant access-control test`

## Shared interface rules

Before coding in parallel, agree and document:
- Device and interface names.
- IPv4/IPv6 subnet allocation.
- VLAN and VXLAN VNI mapping.
- Tenant and BMS identities.
- API endpoints, request/response formats and error handling.
- Metric names, units, sampling interval and thresholds.
- How recovery actions are requested and verified.

Record the agreed values in `docs/architecture/ADDRESSING_PLAN.md` and `docs/architecture/ARCHITECTURE_OVERVIEW.md`.

## Evidence rules

For each test, record:
- Test ID and component.
- Preconditions and exact command/configuration.
- Expected result.
- Actual result.
- Pass/fail.
- Relevant log, screenshot or measurement file.
- Date and commit hash where practical.

Never fabricate, edit to misrepresent, or estimate test results. Keep raw outputs where possible.

## Integration sequence

1. C2 provides a minimal reproducible topology.
2. C1 defines intent and schema against the agreed network model.
3. C4 applies and verifies configuration using the agreed API.
4. C3 tests both methods on the agreed topology.
5. C5 collects metrics and exercises recovery.
6. C6 tests the agreed security boundary.
7. All members run end-to-end and regression tests.
