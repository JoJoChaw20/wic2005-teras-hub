# Curveball Grafana screenshots (run 13)

Captured on 28 December 2026 (UTC+8) from the live Grafana dashboard **Teras Hub | Network Operations**. The run used the submission branch at `f8850f9`, whose code is identical to `main` at `91a6cc7`, and the same isolated lab, monitoring deployment and B2-only fault as the [automated acceptance](../run-12-automated/README.md). Automatic recovery was disabled. Screenshots were taken with headless Edge at a 1920×1080 viewport and are unmodified.

| Stage | Dashboard | Alerts |
|---|---|---|
| 1. Healthy: research Up over IPv4 and IPv6 | [01-healthy-up-dashboard.png](01-healthy-up-dashboard.png) | |
| 2. B2-only TCP 8080 fault: research Down while every start-up panel stays green | [02-b2-fault-down-dashboard.png](02-b2-fault-down-dashboard.png) | [Research service down, firing](02-b2-fault-down-alerts.png) |
| 3. Fault removed: research Up again | [03-restored-up-dashboard.png](03-restored-up-dashboard.png) | |
| 4. Research worker stopped: research Unknown | [04-worker-stopped-unknown-dashboard.png](04-worker-stopped-unknown-dashboard.png) | [Research observations unknown or stale, firing](04-worker-stopped-unknown-alerts.png) |

Screenshot 2 shows the original curveball problem and its fix side by side. The start-up panels (round-trip time, TCP 8080 service, TCP 8081 policy, A2 identity) stay green. Before the fix, these were the only panels on the dashboard. The research panels added by ADR-007 now show the outage as Down.

## Timings

From [events.jsonl](events.jsonl):

| Transition | Time after trigger |
|---|---:|
| Fault injected → research Down on both families | 8.2 s |
| Fault injected → "Research service down" alert firing | 54.8 s |
| Fault removed → research Up | 4.1 s |
| Worker stopped → research Unknown | 4.1 s |
| Worker stopped → "Research observations unknown or stale" alert firing | 48.5 s |

All containers, volumes, the exporter image and the temporary Grafana password were removed after capture.
