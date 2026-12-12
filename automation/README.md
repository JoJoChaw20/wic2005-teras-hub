# C4 — Safe change pipeline (ADR-004)

Status: stage 1 (check intent) is built and tested. The reconciliation service and stages
2–4 are designed in ADR-004 and come next, on C2's network.

## Stages

| Stage | What it does | Status |
|---|---|---|
| 1. Check intent | `validate.py`: YANG instance validation, then semantic preflight. Invalid → stop, zero writes. Prints the intent fingerprint: SHA-256 of the checked data in canonical JSON (comments and key order ignored, rule order kept). | Built |
| 2. Plan | `POST /plan`, read-only: compares the validated intent with live managed configuration; returns the intent hash, observed-configuration hash and ordered delta. | Next |
| 3. Apply | `POST /apply` with the expected hash; rechecked under a single-writer lock; dependency order: fabric → tunnels → isolation policy → tenant admission. | Next |
| 4. Verify | `GET /operations/{id}`: device changes, partial failures, readback plus allowed/denied/isolation probes. A rerun must give an empty delta and zero writes. | Next |

Drift: a non-empty plan for an unchanged intent means a hand change; it is reported, never ignored.

## Endpoints to implement (not a built-in course API)

| Method and path | Meaning |
|---|---|
| `GET /state` | Readback of managed configuration: FRR addresses/OSPF settings, OVS ports/tunnels, owned OpenFlow entries (table, priority, cookie, match, ordered actions). Counters, learned MAC/ARP and computed routes are excluded. |
| `POST /plan` | Read-only diff; records intent hash + observed hash. |
| `POST /apply` | Requires the expected observed hash; single writer; returns an operation ID. |
| `GET /operations/{id}` | Changed objects, failures, verification results. |

The API listens on host loopback only and needs a token from the environment (ADR-006).
Unsupported changes or unexpected permissive state stop the run; unrelated objects are never deleted.

```bash
python3 automation/validate.py intent/teras-hub.yaml
sh tests/run_c1_tests.sh
```

## Checked on every pull request

`.github/workflows/c1-check.yml` runs pyang, the validator and all C1 tests on every pull request
and push to `main`, with pinned tool versions (pyang 2.7.1, PyYAML 6.0.2, Ubuntu 24.04's yanglint).
To make it block bad merges, the repository owner turns on branch protection for `main` and
requires the `c1-check` status (Settings → Branches).
