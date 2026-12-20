# C5 monitoring

For the opt-in C4 namespace probes and manual live checks, see [Phase 1A](LIVE_PHASE_1A.md).
For the local collector's bounded history and freshness checks, see [Phase 1B](LIVE_PHASE_1B.md). For the opt-in C4 live exporter, Grafana dashboard and local alert delivery, see [Phase 1C](LIVE_PHASE_1C.md). The standalone Compose demo remains available below.

The [Phase 3 observer](../recovery/PHASE_3.md) reads the same schema-v2 history
and brackets the original probe timestamps with C4 managed-state readbacks.
The [Phase 4 lab](../recovery/PHASE_4.md) adds independent endpoint controls
for the exact guarded repair and preserves the existing Grafana notification path.

The Python exporter sends ICMP echo requests and opens TCP connections from its own network namespace. It exposes the latest observations at `/metrics`. Prometheus scrapes the exporter and stores a timestamped history in the `prometheus-data` Docker volume. Grafana provisions a Prometheus data source and a dashboard for RTT, packet loss, link reachability, TCP reachability, probe freshness and scrape status. The design follows [ADR-005](../docs/adr/ADR-005.md).

```text
Network targets ← ICMP/TCP probes from Python exporter
Python exporter /metrics → Prometheus → Grafana
```

## Run the standalone demo

Start Docker with Linux containers and Docker Compose v2. Run the following command from the repository root.

```sh
docker compose -f monitoring/docker-compose.yml --profile demo up --build -d --wait
```

- [Grafana dashboard](http://localhost:3000/d/teras-c5-monitoring) opens in anonymous Viewer mode without a login.
- [Prometheus scrape targets](http://localhost:9090/targets) should show `teras-monitoring` as up. In [Prometheus](http://localhost:9090/query), try `teras_probe_tcp_up{environment="simulated"}`.

Allow a few scrape intervals for the first completed probe to appear. The demo uses a disposable Docker container listening on TCP 8080. The measurements describe the local Docker path and are labelled `environment="simulated"` in Prometheus and the dashboard legends. Keep demo outputs out of C2/C5 topology evidence.

The exporter health check only requires a working `/metrics` endpoint. Prometheus and Grafana have their own readiness checks. Compose restarts these three services if they exit, unless they were explicitly stopped.

Grafana and Prometheus publish their host ports on `127.0.0.1`. Use Docker Engine 28 or newer for localhost port isolation from hosts on the same network segment. Anyone who can reach Grafana can query the provisioned Prometheus data source, including target names and addresses. Keep anonymous Viewer access on a trusted host and Compose network. [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/) · [Grafana anonymous access guidance](https://grafana.com/docs/grafana/latest/setup-grafana/configure-security/#implications-of-enabling-anonymous-access-to-dashboards)

To see what happens when a target is unavailable, stop the demo target, leave the exporter running for a few scrapes, then start the target again.

```sh
docker compose -f monitoring/docker-compose.yml --profile demo stop demo-target
docker compose -f monitoring/docker-compose.yml --profile demo start demo-target
```

Docker may remove the stopped target's DNS record. In that case the probe shows **Unknown** while the Prometheus scrape remains **Up**. The automated test for a refused connection uses a real local socket and exercises the TCP **Down** state.

This command stops the stack and retains the Prometheus volume.

```sh
docker compose -f monitoring/docker-compose.yml --profile demo down
```

## Measurements

| Prometheus metric | Meaning |
| --- | --- |
| `teras_probe_rtt_milliseconds` | Mean RTT in milliseconds across the replies from the latest ICMP batch. Missing replies contribute no RTT and a batch with zero replies yields `NaN`. |
| `teras_probe_packet_loss_ratio` | `(requests sent − echo replies received) / requests sent` over one complete batch. From 0 to 1 in Prometheus and displayed as a percentage in Grafana. A complete batch with no replies yields 1. |
| `teras_probe_link_up` | 1 for one or more echo replies, 0 for a complete batch with no replies, or −1 when unknown. |
| `teras_probe_tcp_up` | 1 for a successful TCP connection, 0 for refusal, timeout or an unreachable route or host, or −1 when unknown. This series exists for targets with `tcp_port`. |
| `teras_probe_completed_timestamp_seconds` | Target-level Unix timestamp in seconds. Uses the older of the latest ICMP and TCP results when both are configured, or the latest ICMP result for an ICMP-only target. `NaN` until all required probes complete once. |
| `teras_probe_stale` | 1 when any configured probe for the target is stale or has yet to complete. Otherwise 0. |
| `teras_probe_result_timestamp_seconds` | Unix timestamp in seconds for the latest result of each `probe="icmp"` or `probe="tcp"`, including probe errors. `NaN` before that probe first completes. |
| `teras_probe_result_stale` | 1 before that probe first completes or once its result age reaches `stale_after_seconds`. Otherwise 0. This metric feeds the dashboard's freshness panel. |
| `up{job="teras-monitoring"}` | Prometheus-generated scrape status. 0 means Prometheus could not scrape the exporter. |

The packet-loss window covers one complete Linux `iputils-ping` batch. A batch sends `ping_count` requests at one-second spacing. The demo sends requests at roughly zero, one and two seconds, then the batch ends after reply collection. Duplicate replies can contribute to the ping RTT average. Prometheus timestamps each scrape separately from probe completion.

ICMP and TCP run on independent schedules for each target. A probe error such as unresolved DNS, a missing ping binary or an incomplete ICMP batch yields **Unknown** for that probe. Expired ICMP results yield **Unknown** for link status and `NaN` for RTT and loss. Expired TCP results yield **Unknown** for the service. The last completion timestamps remain available while Prometheus can still scrape the exporter.

## Configure and integrate

The settings in this section apply to the standalone active-probe exporter. C4-managed monitoring uses the snapshot reader and deployment in the [Phase 1C guide](LIVE_PHASE_1C.md).

Copy [config/targets.yml](config/targets.yml) for each probe source. Set `source` to the actual probe location, and set a unique `name`, `tenant` and reachable IP address or DNS `address` for each target. Set `tcp_port: 8080` on the A2 entry in A1's configuration. Omit `tcp_port` for ICMP-only targets. Use an explicit IPv4 address from C2 for the ADR-005 A1-to-A2 service test. Set `environment: live` after confirming the target addresses and probe placement. Target metrics carry the environment, source, tenant, name and address as labels. TCP adds the port.

Tune `interval_seconds`, `ping_count`, `timeout_seconds` and `stale_after_seconds` in the target file. Unknown keys, malformed addresses and invalid intervals or ports fail at startup. The demo schedules each probe every five seconds with a 30-second freshness window and a one-second ping reply wait. TCP shares one `timeout_seconds` budget across hostname resolution and connection attempts. If resolution exceeds the budget, the exporter stops the resolver process and reports **Unknown**. A connection timeout reports **Down**. Numeric addresses skip DNS and identify the exact endpoint. The ICMP batch can take longer than the configured interval.

For Compose deployments, set `C5_TARGETS_FILE` to the absolute path to your copy and recreate the exporter to load it. Adjust the independent scrape interval in Prometheus and the corresponding data source interval in Grafana if needed. Use `C5_PROMETHEUS_PORT` and `C5_GRAFANA_PORT` to change the local web ports.

After C2 confirms the topology, configure the live probes.

1. Confirm endpoint addresses, tenant namespaces, probe vantage points and scrape paths with C2. Run the TCP 8080 listener on A2 and run the exporter in A1's namespace so its traffic crosses the intended policy stage. Deploy additional exporters in their respective tenant namespaces when monitoring overlapping tenant addresses.
2. Use the Compose-built exporter image in the confirmed namespace, or run the exporter on a Linux probe host with `iputils-ping` and permission to send ICMP. It accepts `python monitoring/exporter/exporter.py --config PATH --bind ADDRESS --port 9108`. Use a bind address reachable by Prometheus via the agreed scrape path.
3. Copy [prometheus/prometheus.yml](prometheus/prometheus.yml) and replace `exporter:9108` with the confirmed scrape addresses. Set `C5_PROMETHEUS_CONFIG` to the absolute path to that copy and run `docker compose -f monitoring/docker-compose.yml up -d prometheus grafana`. Coordinate any scrape access with C2 so tenant isolation is preserved.
4. Verify that the live series come from the intended namespaces. Capture genuine normal and fault observations under [evidence/c5](../evidence/c5/README.md), recording the probe source, destination, measurement window and fault conditions.

The exporter and dashboard operate independently of C4. The [recovery implementation](../recovery/README.md) covers the simulator. Live recovery depends on the C4 read, check, plan, apply and verify contract so probe failures can be checked against live policy state before approved changes.

## Live tenant service monitoring

The live C4 monitor retains the original A1 → A2 startup stream and runs a
separate IPv4/IPv6 B1 → B2 HTTP worker for the research tenant. Each research
observation must receive HTTP 200 and the expected B2 identity. Producer
generation, sequence, completion time, TCP handshake and observation age are
validated independently of Prometheus scrape and Grafana refresh times.

The dashboard reports **Up** only with fresh expected-identity evidence,
**Down** for a fresh HTTP failure or identity mismatch, and **Unknown** for
missing, stale, invalid or unavailable evidence. The 20-second observation
expiry and separate tenant labels prevent a fresh A1 → A2 success from being
treated as research health. The guarded C4 repair additionally requires both
research families to be fresh and Up; otherwise it refuses the operation
before a managed write.

For deployment, follow the dedicated-volume and credential steps in the
[Phase 4 runbook](../recovery/PHASE_4_RUNBOOK.md), start C4 with both
`--monitor` and `--monitor-share /monitor`, then set `C5_LIVE_VOLUME` to that existing volume
and `C5_GRAFANA_PASSWORD_FILE` to the generated secret file. Run
`pwsh -NoProfile -File scripts/deploy-curveball.ps1` from the repository root.
The deployment builds the exporter, starts the existing Prometheus/Grafana
stack, validates the Prometheus rules and confirms authenticated dashboard
provisioning. It does not enable automatic recovery; C4's guarded mode remains
an explicit separate opt-in.

The isolated regression command is
`pwsh -NoProfile -File monitoring/tests/check-live-stack.ps1`. It uses a
disposable synthetic snapshot publisher to prove Up, Down and stale Unknown
dashboard and alert states; it does not replace the live C4 combined-fault
acceptance or serve as evidence of actual tenant traffic.

The integrated real-observation acceptance evidence is in
[`run-11-live-grafana`](../evidence/curveball/run-11-live-grafana/README.md).
It verifies both research address families through the deployed exporter and
Prometheus data source, confirms Down/Unknown alert state, and records the
observation and alert timing separately. The test uses an isolated C4 lab and
leaves automatic recovery disabled.

## Tests

Use Python 3.12 or later. Install the dependencies from the repository root.

```sh
python -m pip install -r monitoring/exporter/requirements.txt
```

In PowerShell, run the tests with:

```powershell
$env:PYTHONPATH = "monitoring/exporter"
python -m unittest discover -s monitoring/tests -v
```

On Linux or macOS, set the import path for the test command.

```sh
PYTHONPATH=monitoring/exporter python -m unittest discover -s monitoring/tests -v
```

The tests use ICMP command fixtures, Prometheus metric exposition and disposable loopback TCP sockets. The Docker demo exercises the exporter with actual ICMP and TCP packets inside a standalone development network.

## Limitations

ICMP is an end-to-end reachability signal. Filtering or rate limiting can look like loss and a working alternate route can hide an individual interface failure. Standalone TCP confirms a handshake. Overlapping tenants require separate probe vantage points. The standalone non-root exporter needs permission to send ICMP echo requests in its deployed namespace. Resolver process startup and cleanup can add operating-system overhead to its TCP deadline. Phase 1C provides a separate local alert delivery path. Live recovery mutation remains disabled.
