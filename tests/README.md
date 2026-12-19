# Tests

Run the maintained guarded-recovery acceptance from the repository root in
PowerShell 7, with Docker Desktop and the documented C2/C3 lab image available:

```powershell
pwsh -NoProfile -File scripts/check-integration.ps1 -Image teras-c3:dev
```

The launcher creates an isolated network-none lab, injects the single approved
rule-10 fault, checks protected recovery and unchanged resource fingerprints,
then verifies refusal after monitoring-worker failure. It also checks roles,
origin restrictions and no-op behavior. It removes only its own labeled lab and
volume. Results go to a fresh `.cache/integration-*` directory; use
`-EvidenceDirectory PATH` to choose an empty directory. No dashboard is started.

`phase4_live_acceptance.py` retains the archived Phase 4 assertions and fixed
fault/bootstrap fixtures. Only GET `/state` and `/recovery/state` responses with
HTTP 409 and `error=writer_busy` can retry, within a 15-second retry budget.
Every retry is logged without credentials. Writes, other status codes,
transport failures and malformed responses are never retried. This leaves the
historical runner and recorded results under `evidence/` unchanged.

The retry regression tests are included in the existing C4 CI test pattern:

```sh
python -B -m unittest discover -s tests -p 'test_c4_*.py' -v
```

Use the [Phase 4 runbook](../recovery/PHASE_4_RUNBOOK.md) for the manual dashboard
demonstration and [final acceptance matrix](../evidence/integration/phase5-run-01/acceptance.md)
for the scope of the earlier C1–C6 verification.
