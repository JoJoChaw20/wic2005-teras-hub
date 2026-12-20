# C7 curveball evidence (ADR-007)

Use these runs for the accepted proof. They preserve the pre-fix comparison,
post-fix Grafana observations and the guarded-repair decision.

## Start here

1. [Pre-fix baseline](run-01-baseline-04/README.md) — a 360-second B2-only
   outage left the startup dashboard projection green, with no research series.
2. [Post-fix C4 and Grafana evidence](../integration/readback-retry-run-03/README.md)
   — real C4 recovery admission refused the combined research outage without
   writes, then made one verified repair after research recovered.
3. [Live Grafana observations](run-11-live-grafana/README.md) — both research
   families transitioned Up → Down → Up; missing observations became Unknown.
4. [Decision](../../docs/adr/ADR-007.md) ·
   [Implementation and acceptance status](../../docs/curveball/PLAN.md).

Accepted evidence: run 11 (live Grafana) and run 12 (automated, two passing
runs). Earlier runs are retained as development history.
