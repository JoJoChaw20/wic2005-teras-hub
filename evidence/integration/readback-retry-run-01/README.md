# Acceptance readback contention fix

Baseline: `0d6cb08002c689faa0a7cab2446a847870a2f2ef`, with the new maintained
runner and retry tests uncommitted during verification. The exact runner hash,
image ID, UTC start time and working-tree status are in [provenance](provenance.json).

The earlier final review restored rule 10 successfully but the archived runner
then asserted that its immediate operator `/state` read returned 200. C4 returned
409 `writer_busy` because the scheduler held the coherent readback lock. That
failed run and all historical evidence are preserved.

The maintained [runner](../../../tests/phase4_live_acceptance.py) retains all 18
original acceptance assertions and uses the existing fixed bootstrap/fault
fixtures. Only GET `/state` and `/recovery/state` with 409 `writer_busy` can retry,
within a 15-second retry budget. Connections close between attempts. Each retry
is logged. Mutations, other errors and transport/JSON failures are not retried.
No service authorization, locking, recovery limits or verification was changed.

## Fresh results

| Check | Result |
|---|---|
| Existing C4 tests plus eight retry regression tests | 47 passed; zero failures or skips |
| Live roles, origin restrictions, no-op and used-plan rejection | Passed, zero additional writes |
| Actual readback contention | Five `/state` retries, followed by successful readback |
| Protected rule-10 repair | Verified, exactly one restoration write |
| Independent pre/post traffic controls | All 17 before and 17 after passed |
| Full managed resource digests after repair | Exactly equal to baseline |
| Worker loss | Snapshot failed; protected monitoring became unavailable; no additional writes or operations |
| Fault to verified recovery | 23,267.403 ms, one lab observation |
| Shutdown | Admission disabled, dedicated lab exited 0 and its container/volume removed |

[Unit results](c4-tests.txt) · [Live roles](roles.jsonl) ·
[Acceptance timeline, retries and operation](guarded-live.jsonl) ·
[Redacted audit](audit.jsonl) · [Isolation](isolation.txt) · [Shutdown](stop.txt)

The managed write counter was 125 before the fault and 126 after restoration
and worker-loss verification. The separately counted fault deleted exactly one
approved flow. The recovery operation was `9c4cc76bd93440b09c32b620056e8dd0`.

## Reproduction

From the repository root with Docker Desktop and the documented lab image:

```powershell
docker run --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c3:dev -B -m unittest discover -s tests -p 'test_c4_*.py' -v
pwsh -NoProfile -File scripts/check-integration.ps1 -Image teras-c3:dev
```

This verification used an empty ignored cache destination; the listed outputs
were copied here unchanged afterwards. The launcher defaults to a new cache
directory and refuses a nonempty evidence destination. Review credentials before
sharing any new outputs.

This resolves the final review's acceptance-test blocker for the existing lab
scope. It does not add research monitoring or implement the curveball. Earlier
limits remain: SSH forwarding is documented rather than deployed; simultaneous
ECMP distribution is unmeasured; the historical collector rejection cause is
unresolved. Grafana was not redeployed in this targeted run.
