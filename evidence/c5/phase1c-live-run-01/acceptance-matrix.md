# Phase 1C controlled live acceptance

The implementation baseline is `a7af86184a35cab2f4a777df1eb688dc420908de` on `feature/c5-c6-integration`. See [commands](commands.md), [issues](issues.md), and [timing measurements](notification-latencies.md).

| Check | Status | Evidence |
|---|---|---|
| Git baseline, branch tips, working tree and full implementation diff | PASS | [Git](git-preflight.txt), [remote](remote-preflight.txt), [tracked diff](tracked-phase1c.diff), [untracked diff](untracked-phase1c.diff). |
| All 90 prior evidence files match | PASS | [Pre-implementation](historical-sha256-before.txt), [final](historical-sha256-final.txt). |
| Docker versions and starting resource inventory | PASS | [Docker](docker-preflight.txt), [Compose](compose-version.txt), [package versions](lab-packages.txt). |
| Private PID namespace, network none, and read-only repository mount | PASS | [Runtime isolation](runtime-isolation.json). |
| Restored umask 0022, C4 token root:root 0600, five Zebra instances and C4 in sync | PASS | [Startup](startup.txt), [genuine process evidence](live-baseline.jsonl). |
| Eight persistent listeners and actual A1 worker network namespace | PASS | [Genuine baseline](live-baseline.jsonl). |
| Schema 2 snapshot, lab/worker generations, publication and retention | PASS | [Matching snapshot](live-coherent-snapshot.json) and [bookkeeping](live-baseline.jsonl). |
| Dedicated directory root:65534 0750, files root:65534 0640, exporter UID/GID and read-only access | PASS | [Share](share-list.txt), [access attempts](exporter-permission-check.txt), [runtime](runtime-isolation.json). |
| Second writer rejected and active publication continued | PASS | [Writer lock](writer-lock.json). |
| Atomic replacement visible through the exporter mount | PASS | [Inode and sequence evidence](live-atomic-replacement.json). |
| Missing, stale, other-generation, malformed, insecure-permission fixture data fail closed | PASS | [Synthetic fixtures](synthetic-fail-closed.json), [malformed fixture](synthetic-malformed-state-polls.json), [eight targeted tests](synthetic-run.txt). |
| Healthy live scrape and recording rules | PASS | [Targets](prometheus-targets.json), [rules](prometheus-rules.json), [healthy recorded signals](live-healthy-alert-signals.json). |
| Metrics correlated by completion timestamp with all six actual observations | PASS | [Prometheus](live-coherent-prometheus-values.json), [snapshot](live-coherent-snapshot.json). |
| Repeated scrapes, bounded labels and no unsupported packet loss or simulation | PASS | [51 repeated pairs](repeated-live-scrapes.json), [coherent metrics](live-coherent-prometheus-values.json), [lifecycle comparisons](lifecycle-results.txt). |
| IPv4 and IPv6 ICMP RTT, 8080 handshake and correct A2 identity | PASS | [Genuine probes and controls](live-baseline.jsonl), [actual scrape values](live-coherent-prometheus-values.json). |
| Both 8081 pre-handshake timeouts, A2-local positive controls and read-only policy correlation | PASS | [Genuine controls](live-baseline.jsonl), [OpenFlow 1.3 readback](policy-readback.txt). A timeout on its own is inconclusive. |
| Expected denial and normal bounded eviction do not trigger outage/invalid history alerts | PASS | [Genuine snapshot](live-coherent-snapshot.json), [healthy signals](live-healthy-alert-signals.json), [healthy Grafana alerts](grafana-healthy-alert-state.json). |
| Render all ten live panels in an authenticated browser, correct units and dual-stack displays, no RTT interpolation across gaps | PASS | [Failure view](grafana-failure-listener.png), [normal view](grafana-normal.png), [restored view](grafana-restored.png). |
| Dashboard styles unavailable and normally full history without misleading health colors | FAIL | [Failure view](grafana-failure-listener.png) and [restored view](grafana-restored.png). Probe states and history validity are correct. Retained capacity is green NaN when unavailable and red 100% during normal eviction. |
| Live and standalone distinguishable | PASS | The live title includes “Live Monitoring” and the mode panel identifies live collection. The standalone dashboard has a different title and contains packet loss. [Live provisioned dashboard](grafana-dashboard-provisioned.json). |
| Worker failure, collector alert, restart and resolution | PASS | [Failed snapshot](live-worker-failed-snapshot.json), [receipt timing](live-worker-timing.json), [receipts](live-worker-webhook-receipts.json), [restored snapshot](live-worker-after-snapshot.json). |
| Listener failure, collector alert, restart and resolution | PASS | [Failed snapshot](live-listener-failed-snapshot.json), [receipt timing](live-listener-timing.json), [receipts](live-listener-webhook-receipts.json), [restored snapshot](live-listener-after-snapshot.json). |
| Abrupt C4 termination expires old successes and recovery accepts a new generation | PASS | [Expiry proof](live-abrupt-expiry-proof.json), [timing](live-abrupt-timing.json), [receipts](live-abrupt-webhook-receipts.json). |
| Exporter failure independently detectable, alerts fire and resolve | PASS | [Timing](live-exporter-timing.json), [receipts](live-exporter-webhook-receipts.json). |
| Invalid history alert | PASS | [Isolated synthetic retest transitions](synthetic-retest-malformed-state-polls.json), [receipts](synthetic-retest-malformed-webhook-receipts.json). |
| 8080 degraded alert | PASS | [Synthetic state transitions](synthetic-service-state-polls.json), [receipts](synthetic-service-webhook-receipts.json). |
| Unexpected 8081 allowance alert | PASS | [Synthetic state transitions](synthetic-policy-state-polls.json), [receipts](synthetic-policy-webhook-receipts.json). |
| Wrong endpoint identity alert | PASS | [Synthetic state transitions](synthetic-identity-state-polls.json), [receipts](synthetic-identity-webhook-receipts.json). |
| Receiver loopback only, no external destinations or recovery path | PASS | [Runtime namespace and port binding](runtime-isolation.json), [Grafana contact point](grafana-contact-points.json). Receiver shares Grafana's network namespace. |
| Original webhook request bodies | NOT RUN | The receiver intentionally discards original request bodies and records sanitized status with its own timestamp and ID. Per-case receipt records are included. |
| Docker socket absent, C4 isolated, host ports loopback only, Grafana authentication, capabilities dropped | PASS | [Runtime inspection](runtime-isolation.json) and [anonymous access assertion](acceptance.py). Exporter and Prometheus use only the internal bridge. Grafana uses an additional bridge for Docker Desktop to publish its loopback port. |
| Fingerprints, managed endpoint interfaces and routes, operation IDs, no monitoring-triggered apply | PASS | [Before](live-managed-state-before.json), [worker failure](live-worker-managed-state.json), [listener failure](live-listener-managed-state.json), [final](live-final-managed-state.json), [C4 audit](live-c4-audit.jsonl). Three intentional lab starts add three build operation IDs. |
| Targeted offline regression | PASS | [Eight Python exporter tests](synthetic-run.txt), [six Prometheus rules](promtool-check.txt), [four rule cases](promtool-tests.txt). |
| Clean shutdown, worker/listeners reaped and publication removed | PASS | [Exit state](lab-after-stop.txt), [observer](shutdown-observer.jsonl), [share after stop](share-after-stop.txt). |
| Only dedicated Docker resources cleaned up | PASS | [Preflight](docker-preflight.txt), [cleanup](cleanup.txt), [inventory comparison](docker-inventory-comparison.txt). |
| Live tenant policy fault testing, recovery applies, Phase 2 | NOT RUN | Outside this acceptance. OpenFlow rule 10 was read and remained installed. |
