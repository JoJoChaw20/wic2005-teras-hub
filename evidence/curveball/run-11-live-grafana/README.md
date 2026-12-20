# Integrated live C4-to-Grafana acceptance

This isolated acceptance connects the real C4 research observation volume to
the deployed exporter, Prometheus and provisioned Grafana stack. C4 automatic
recovery remained disabled throughout. Credentials were generated for the
temporary test stack and are not included in this evidence.

## Results

| Stage | Observed result |
|---|---|
| Healthy baseline | Real B1 → B2 HTTP identity observations were fresh and Up over IPv4 and IPv6. Their recorded ages were under one second. |
| B2-only outage | A TCP 8080 ingress drop was installed only in B2's network namespace. The per-family `teras_research_service_up` samples were both `0` about 8 seconds after fault injection; both endpoint identity metrics reported the service unavailable. The Grafana Down alert was observed active by about 53 seconds after injection. |
| Recovery | The isolated nftables table was removed. Both families returned to Up and the aggregate service health recovered. |
| Missing observations | Only the research probe worker was stopped; C4 and the exporter remained running. The research collector became unavailable and both observation-stale metrics became `1` about 4 seconds after the worker stop. Aggregate service health was Unknown and the Grafana Unknown alert was observed active by about 55 seconds. |

Detection timestamps come from Prometheus sample timestamps and are distinct
from the later times at which the alert API was polled and observed active.
The evidence does not claim that alert notification latency equals detection
latency.

## Files

- `provenance.json`: revision, image identity, isolated project and recovery
  mode.
- `events.jsonl`: UTC fault, recovery and worker-stop event times.
- `queries.jsonl`: live Prometheus values retrieved through Grafana's
  authenticated data-source proxy.
- `down-families.json`: the strict per-family Down assertion and both raw
  series values (`0`).
- `lab-log.txt`: C4 lab startup/shutdown log.

Grafana provisioning and dashboard readiness were checked by
`scripts/deploy-curveball.ps1`; live metric and alert state were verified
through Grafana's API. The acceptance
used a disposable network-none lab, an isolated observation volume and a
dedicated Compose project; those temporary containers, networks, volumes and
credentials were removed after the run.
