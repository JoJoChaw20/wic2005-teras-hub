# Phase 1C Grafana correction

This run supplements the [original acceptance matrix](../phase1c-live-run-01/acceptance-matrix.md). It uses only synthetic snapshots and the existing unprivileged monitoring stack. Edge screenshots were captured from the authenticated provisioned dashboard.

## Scope and root cause

The branch is `feature/c5-c6-integration` at `a7af86184a35cab2f4a777df1eb688dc420908de`. The only implementation file changed is `monitoring/grafana/live-dashboards/teras-c5-live.json`. The previous dashboard and [file diff](panel-change.diff) are included. In run 01, the retained-capacity field used the stat panel's default threshold colors and had no mapping for NaN. The result was [red 100% under normal eviction](../phase1c-live-run-01/grafana-restored.png) and [green NaN during unavailability](../phase1c-live-run-01/grafana-failure-listener.png).

The retained-capacity field now uses a fixed gray and maps null and NaN to gray “Unavailable.” The existing ratio expression gains the display-only fallback `or on() vector(0 / 0)`, so a completely missing series still renders that label. Both history validity mappings and the query remain intact. The other nine panels, metrics, history handling, recording rules, and Grafana alert definitions retain their prior behavior.

## Verification commands

These commands ran from the repository root in Windows PowerShell. Scripts record the exact Docker, Prometheus, Grafana and browser operations. Compose and the smoke test use the pre-existing `teras-c5-live:phase1c-check` image.

```powershell
$e = 'evidence/c5/phase1c-live-run-02'
git status --short --branch
git rev-parse HEAD
git diff --check
git diff --no-index --check -- "$e/dashboard-before.json" monitoring/grafana/live-dashboards/teras-c5-live.json
python -B -m json.tool monitoring/grafana/live-dashboards/teras-c5-live.json
powershell.exe -NoProfile -File monitoring/tests/check-live-stack.ps1 -Image teras-c5-live:phase1c-check -Port 33308
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B -m unittest discover -s monitoring/tests -p test_live_config.py -v
& "$e/render-check.ps1"
python -B "$e/verify-scope.py"
& "$e/verify-hashes.ps1"
python -B evidence/c5/phase1c-live-run-01/verify-docker-inventory.py
```

The first smoke invocation captured native Docker progress as terminating errors under Windows PowerShell 5.1. Its [failure log](component-smoke-initial-runner-failure.txt) is preserved. Running the existing script as a child PowerShell process allowed it to handle Docker progress and complete under the same test conditions. The first browser test waited for the stat field label, which Grafana hides in its single-stat layout when the entire source series is absent. The retest selected the stable panel heading and verified the actual displayed value and color. See the [initial browser trace](render-check-initial-browser-oracle.txt). The smoke stack and the browser stack used separate projects, volumes, private credentials and loopback ports.

## Browser checks and monitor semantics

| Synthetic state | Expected utilization | Independent validity | Evidence |
|---|---|---|---|
| Partial, 48/96 retained | Gray 50% | Green Valid | [Screenshot](grafana-partial.png) · [Prometheus](prometheus-partial.json) |
| Full, 96/96 retained | Gray 100% | Green Valid | [Screenshot](grafana-full.png) · [Prometheus](prometheus-full.json) |
| Normal eviction, six observations evicted | Gray 100% | Green Valid | [Screenshot](grafana-evicted.png) · [Prometheus](prometheus-evicted.json) |
| Unavailable publication from stale fixture | Gray Unavailable | Gray Unavailable | [Screenshot](grafana-unavailable.png) · [Prometheus](prometheus-unavailable.json) |
| Explicitly invalid retained stream | Gray Unavailable | Red Invalid | [Screenshot](grafana-invalid.png) · [Prometheus](prometheus-invalid.json) |
| No utilization series after stopping synthetic exporter | Gray Unavailable | No validity sample | [Screenshot](grafana-missing-series.png) · [Prometheus](prometheus-missing-series.json) |
| Restored, 24/96 retained | Gray 25% | Green Valid | [Screenshot](grafana-restored.png) · [Prometheus](prometheus-restored.json) |

The run checks actual Grafana field text and computed colors, all ten dashboard panels and their query results, and the recorded alert signals for every fixture. The six provisioned Grafana rules match the run-01 definitions. The component smoke checks delivery of both firing and resolved notifications to the local receiver. Three existing configuration tests passed. [Browser transcript](render-check.txt) · [Smoke transcript](component-smoke.txt) · [Configuration tests](live-config-tests.txt) · [Restored dashboard queries](all-dashboard-queries-restored.json) · [Compared alert definitions](unchanged-alert-definitions.json)

## Run-01 disposition

Updated Phase 1C status is **34 PASS, 0 FAIL, 0 BLOCKED, 2 NOT RUN**. The targeted retest closes the only failed row. Final sign-off is recommended.

| Original row | Disposition |
|---|---|
| Dashboard styles unavailable and normally full history without misleading health colors | PASS on targeted retest. The original FAIL and screenshots remain part of run 01. |
| Original webhook request bodies | NOT RUN, inapplicable to Phase 1C sign-off. The deployed receiver intentionally discards the bodies and stores sanitized timestamped firing and resolved receipts. Delivery was verified. |
| Live tenant policy fault testing, recovery applies, Phase 2 | NOT RUN, deferred beyond Phase 1C. These actions are outside the approved monitoring acceptance. Original policy was verified by readback and controls. |

The initial startup recorded one build operation. The three added operations were expected C4 startup builds after the worker, listener and abrupt-stop restarts. The exporter restart added none. The run-01 audit contains only C4 service lifecycle events. The fingerprints, interfaces and routes match. [Operation verification](scope-and-lifecycle.txt)

The complete privileged acceptance was not rerun. This change is limited to presentation, with targeted validation using the same provisioned Grafana dashboard and metric interfaces. No live policy change, recovery apply, or Git write operation took place. Live automatic recovery remains disabled. [Hash verification](hash-verification.txt) · [Docker cleanup](docker-cleanup.txt)
