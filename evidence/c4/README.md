# C4 evidence

Produced by `sh tests/run_c4_tests.sh /evidence/data` inside `teras-c3:dev` (see
[automation/README.md](../../automation/README.md)). Copy a finished run here as
`run-NN/` with its `run.txt`. Nothing in this folder is written by hand.

## What each file shows

| File | Shows |
|---|---|
| `run.txt` | Full console output: package versions, kernel, unit tests, rebuild, demo PASS/FAIL lines |
| `rebuild/summary.json` | One-command rebuild: planned changes, writes, build time, intent and observed fingerprints, second plan = 0 changes, traffic checks |
| `rebuild/plan-1.json`, `apply-1.json`, `plan-2.json` | The full build plan, every write command with its time, and the empty second plan |
| `rebuild/packets/` | C3's packet matrix on the C4-built network (sender and receiver captures) |
| `demo/demo.json` | Each ADR-004 check: claim, PASS/FAIL and the facts behind it |
| `demo/steps/*.json` | Raw API responses for the invalid intent, build, drift, repair, injected failure, C5 repair and intent change |
| `demo/audit.jsonl` | Service audit log (event names and server-made IDs only; no tokens or bodies) |
| `demo/store/`, `rebuild/store/` | Every plan and operation as saved by C4 (the on-disk history) |

## Demo checks (ADR-004 and the C2 handoff, item 5)

| # | Check | Pass condition |
|---|---|---|
| 1 | Token | No token and wrong token → 401 |
| 2 | Invalid intent | 422 `invalid_intent`, zero writes, observed fingerprint unchanged |
| 3 | Build | Whole network from the intent; readback in sync; OSPF FULL and ECMP routes match |
| – | Traffic | Same-tenant ping (IPv4/IPv6), HTTP identity, 1450 MTU, C3 packet matrix |
| 4 | Idempotent | Second plan empty; its apply makes zero writes |
| 5 | Drift | Rule 10 deleted and S1 OSPF cost changed by hand → exactly those two objects |
| 6 | Stale plan | Another hand change after planning → 409 `stale_plan`, zero writes |
| 7 | Repair | Fresh plan repairs all three; next plan empty; reusing a plan → 409 |
| 8 | Single writer | Two real applies: the second gets 409 `writer_busy`; retried after the first finishes, its plan is stale (409) |
| 9 | Partial failure | Injected failure (test hook) → rolled back; fingerprint equals the planned-from state |
| 10 | C5 limits | Experiment mode → refused; plan with a fabric change → refused; rule-10-only repair → succeeds |
| 11 | Bundle atomic | A flow batch with one switch-rejected flow: with `--bundle` nothing changes; without it the rest is applied |
| 12 | History | A restarted engine reads saved operations; an old unapplied plan is `expired` and refused |
| 13 | Intent change | `no-ipv6-service`: only rule 20/21 cookies disappear; IPv6 HTTP denied, IPv4 allowed |
| 14 | Revert | Reapplying baseline gives the exact original observed fingerprint |
| 15 | Final | `GET /state` in sync |

## Runs

### Latest guarded live acceptance

The [post-Curveball C4/C5 acceptance](../integration/readback-retry-run-03/README.md)
records a combined B2 outage and rule-10 fault. C4 refused with
`research_service_not_healthy`, zero writes and no protected operation; after
the research service recovered, exactly one verified rule-10 write completed.
The [live Grafana observation run](../curveball/run-11-live-grafana/README.md)
separately verifies real Up/Down/Unknown states and alerts.

### [run-02](run-02/run.txt) — 17 Dec 2026, Docker Desktop (WSL2 kernel 6.18), image `teras-c3:dev` (current version)

All passed: 20 unit tests, the rebuild and all 17 demo checks (11:50–11:52 UTC).
Same results as run-01 for every shared check, including the same observed
fingerprint `5cbb108a…2420`. New in this version:

| Check | Result |
|---|---|
| Single writer (real) | Apply B arrived while apply A held the lock → 409 `writer_busy`; A succeeded; B retried → 409 `stale_plan` |
| Bundle atomic | One switch-rejected flow in the batch → `OFPBFC_MSG_FAILED`, table unchanged; without `--bundle` the other flows were applied |
| History | 20 plan/operation files saved; a restarted engine read the build operation; an unapplied old plan was `expired` and refused (`plan_expired`) |
| Rebuild | 107 changes, 147 writes, 21.2 s; second plan empty; 20 ping directions and 122 packet cases |


### [run-01](run-01/run.txt) — 17 Dec 2026, Docker Desktop (WSL2 kernel 6.18), image `teras-c3:dev`

All passed: 18 unit tests, the rebuild and all 15 demo checks (11:29–11:31 UTC).
This run used the first C4 version: policy writes without `--bundle`, no saved
history, and the lock check used a simulated writer. Those three were improved
afterwards; see the next run.

| Item | Result |
|---|---|
| Rebuild | 107 planned changes, 147 writes, built in 20.1 s (substrate 5.7 s); second plan 0 changes |
| Intent fingerprint | `ab9c0a02…84a3` (same as the C1 evidence) |
| Observed fingerprint | `5cbb108a…2420`, identical in the separate rebuild and demo labs, and again after the change-and-revert |
| Traffic | 20 same-tenant ping directions (IPv4 + IPv6); C3 packet matrix 122 cases, before and after the revert |
| Invalid intent / stale plan / lock | 422 / 409 `stale_plan` / 409 `writer_busy`, each with 0 writes |
| Drift repair | 3 objects (S1 OSPF cost, L2 `vx100` MTU, rule 10), 5 writes, A1 closed during the policy write |
| Injected failure | 2 writes undone; fingerprint back to the planned-from state |
| C5 | Refused in experiment mode and for a plan with a fabric change; rule-10-only repair in 3 writes |
| Intent change | Only cookies `0xc30000140000` and `0xc30000150000` removed; IPv6 HTTP A1→A2 denied, IPv4 allowed |

Notes: C3's probe always keeps its capture in `packets-capture-attempts/attempt-01`
and copies it to `packets/` when it passes; there were no retries (no
`capture-error.txt`). Removing rules 20/21 rewrites 44 → 42 flows because C3
numbers priorities by rule position. Daemon logs are in `daemon-logs/` locally but are not committed (`*.log` is ignored).
