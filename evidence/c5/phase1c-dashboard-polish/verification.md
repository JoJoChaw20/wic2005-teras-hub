# Teras Hub Network Operations dashboard

The provisioned dashboard UID is still `teras-c5-live`. The visible title is **Teras Hub | Network Operations**. The dashboard is native Grafana text, stat, time series and table panels. The header identifies the Start-up tenant, the A1 to A2 probe path, the dual-stack scope, and monitoring-only operation with automatic recovery disabled.

The large RTT panel uses cyan for IPv4 and purple for IPv6. KPI values are fixed-size. Both TCP headline cards summarize the two IP families while the table shows each family independently. A genuinely failed service or unexpected allowance takes precedence over an unknown family in the headline. The table shows separate 8080 and 8081 handshake states, application service, policy, and A2 identity. It labels the affected rows with the underlying per-probe stale status. The age graph retains all six probe streams. RTT and age graphs preserve gaps. The pipeline panel distinguishes exporter scrape health from C4 collector, worker and listener health. The history panel retains its original independent validity and neutral utilization formatting.

The first 1366×768 render revealed a clipped context line and two-family stat values that stacked too tightly. The revised header, joint headlines and compact pipeline fix those issues. Earlier validation logs remain in this directory. At 1366×768, use the linked kiosk view for maximum space. All panels fit in the captured viewport and the site footer can still scroll.

## Verification commands

Run from the repo root. The browser harness uses Edge's authenticated local session and saves unmodified PNG screenshots at 1920×1080 and 1366×768.

```powershell
$e = 'evidence/c5/phase1c-dashboard-polish'
python -B -m json.tool monitoring/grafana/live-dashboards/teras-c5-live.json
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B -m unittest discover -s monitoring/tests -p test_live_config.py -v
powershell.exe -NoProfile -File monitoring/tests/check-live-stack.ps1 -Image teras-c5-live:phase1c-check -Port 33310
powershell.exe -NoProfile -File "$e/verify-dashboard.ps1"
python -B "$e/verify-dashboard.py" demo
& "$e/verify-preservation.ps1"
```

The unchanged configuration tests check datasource and live query conventions, no gap interpolation, local alert routing, and container isolation. The existing component smoke checks all provisioned panel queries and firing/resolved loopback delivery. The [synthetic render transcript](browser-synthetic.txt) and [live render transcript](browser-live-verified.txt) cover both viewport sizes. The live lab and Prometheus remained running during the dashboard update. Final presentation was reloaded with `POST /api/admin/provisioning/dashboards/reload` on the demo's authenticated loopback Grafana. [Grafana reload API](https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/api-legacy/admin/)

| State | 1920×1080 | 1366×768 |
|---|---|---|
| Genuine live | [Screenshot](live-1920x1080.png) | [Screenshot](live-1366x768.png) |
| Healthy fixture | [Screenshot](healthy-1920x1080.png) | [Screenshot](healthy-1366x768.png) |
| Unavailable fixture | [Screenshot](unavailable-1920x1080.png) | [Screenshot](unavailable-1366x768.png) |
| Invalid history fixture | [Screenshot](invalid-1920x1080.png) | [Screenshot](invalid-1366x768.png) |
| Restored fixture | [Screenshot](restored-1920x1080.png) | [Screenshot](restored-1366x768.png) |
| Normal retention eviction fixture | [Screenshot](evicted-1920x1080.png) | [Screenshot](evicted-1366x768.png) |

Synthetic status files and fault scenarios used a distinct Docker volume and loopback port. No live policy mutation or recovery apply was performed. Both environments preserve the original alert/probe code. Older evidence is verified by hash. [Source diff](dashboard.diff) · [Preservation check](preservation.txt) · [Final runtime inventory](demo-runtime.txt)

## Manual demo

Open [Teras Hub | Network Operations](http://127.0.0.1:3300/d/teras-c5-live?kiosk) and sign in as `teras-admin`. Read the password locally with `Get-Content -Raw -LiteralPath '.cache/teras-phase1c-demo-4c8f12/grafana-password'` from the repo root.

Cleanup is scoped to that project's exact labels, names, resources and credential path. Run `powershell.exe -NoProfile -File evidence/c5/phase1c-dashboard-polish/stop-demo.ps1` when the demo can be stopped.
