Diagnostic results only: this is not a completed two-backend comparison.

| Backend | Metric | Trials | Min | Median | Max |
|---|---|---:|---:|---:|---:|
| openflow | install_readback_s | 1 | 0.136841 | 0.136841 | 0.136841 |
| openflow | admission_to_service_s | 1 | 2.361004 | 2.361004 | 2.361004 |
| openflow | compile_s | 1 | 0.001554 | 0.001554 | 0.001554 |
| openflow | stage_setup_s | 1 | 0.036347 | 0.036347 | 0.036347 |
| openflow | render_s | 1 | 0.000954 | 0.000954 | 0.000954 |
| openflow | prepare_s | 1 | 0.201118 | 0.201118 | 0.201118 |
| openflow | http_ipv4_median_s | 1 | 0.022672 | 0.022672 | 0.022672 |
| openflow | curl_ipv4_median_s | 1 | 0.004495 | 0.004495 | 0.004495 |
| openflow | ping_ipv4_mean_ms | 1 | 1.243000 | 1.243000 | 1.243000 |
| openflow | ping_ipv4_loss_percent | 1 | 0.000000 | 0.000000 | 0.000000 |
| openflow | http_ipv6_median_s | 1 | 0.013766 | 0.013766 | 0.013766 |
| openflow | curl_ipv6_median_s | 1 | 0.003384 | 0.003384 | 0.003384 |
| openflow | ping_ipv6_mean_ms | 1 | 2.282000 | 2.282000 | 2.282000 |
| openflow | ping_ipv6_loss_percent | 1 | 0.000000 | 0.000000 | 0.000000 |

Units are in metric names: seconds (_s), milliseconds (_ms), or percent. HTTP request wall time includes curl process and namespace command overhead; curl time_total excludes process startup. Admission includes link-up, neighbour discovery/DAD and readiness polling. These are descriptive lab results, not hardware benchmarks or proof of superiority.
