# Pre-fix research outage reproduction

**Result:** Pass — the existing startup-only monitoring remained green while
the research application was unavailable for 360 seconds.

## Provenance and method

- Source revision: `c98938a7a24ef1431699a9f9aa6446de001b457d` (working tree
  contained the new baseline runner; no curveball monitor changes had been
  made).
- Lab image: `teras-c3:dev`,
  `sha256:13e3e90c39b80eecb88c49eff58cfd6642b3efaf1e34110a482109baa0d85a79`.
- Runner: [`baseline.py`](../run-01/baseline.py), executed in a disposable
  privileged Docker container with `--network none`, a read-only repository
  mount and an isolated evidence directory.
- Fault: B2 namespace `inet` input chain, TCP destination port 8080, drop.
  The listener, C4 lab, startup monitor and probe processes remained running.
- Fault period: 360 seconds; 73 concurrent IPv4/IPv6 samples at five-second
  offsets, plus direct checks before and after.

## Results

| Measurement | Before fault | During 360-second fault | After cleanup |
|---|---|---|---|
| A1 → A2 HTTP identity, IPv4/IPv6 | `a2` / success | Fresh startup series remained successful | `a2` / success |
| B1 → B2 HTTP identity, IPv4/IPv6 | `b2` / success | Both families timed out in all recorded research samples | `b2` / success |
| Existing dashboard startup metric projection | `1` | `1` in every sample | `1` |
| Existing research dashboard series | Not present | Not present | Not present |
| C4 managed write attempts | 125 | No additional writes | 125 |

The old dashboard's displayed health is represented here by the actual
generation-validated `status.json` source and the pre-fix exporter mapping to
`teras_live_service_up` for tenant `startup`. The dashboard refreshed every
five seconds, but that refresh did not create a research observation. This
baseline did not capture a pre-fix Grafana browser screenshot; it does not claim
to be one.

## Evidence files

- `timeline.jsonl`: baseline, all 73 aligned outage samples and restored state.
- `status-before.json`, `status-during.json`,
  `status-end-of-outage.json`, `status-after.json`: producer snapshots.
- `baseline.json`: initial fingerprints, write counter and normal requests.
- `fault-table.txt`: exact isolated nftables fault.
- `summary.json`: runner assertions and final result.
- `daemon-logs/`: C4 lab logs retained during cleanup.

Fault removal and the post-fault checks are in the same runner's `finally`
scope. No host firewall, shared intent or other tenant configuration was
changed.
