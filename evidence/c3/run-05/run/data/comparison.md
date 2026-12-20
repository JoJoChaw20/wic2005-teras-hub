Paired descriptive comparison; assess correctness and upkeep alongside these metrics.

| Backend | Metric | Trials | Min | Median | Max |
|---|---|---:|---:|---:|---:|
| nftables | install_readback_s | 5 | 0.091401 | 0.167783 | 0.248694 |
| nftables | admission_to_service_s | 5 | 2.320412 | 2.470841 | 2.924184 |
| nftables | compile_s | 5 | 0.000533 | 0.000893 | 0.001806 |
| nftables | stage_setup_s | 5 | 0.075518 | 0.161173 | 0.223173 |
| nftables | render_s | 5 | 0.000351 | 0.000755 | 0.001257 |
| nftables | prepare_s | 5 | 0.196025 | 0.391024 | 0.561190 |
| nftables | http_ipv4_median_s | 5 | 0.011164 | 0.031097 | 0.034258 |
| nftables | curl_ipv4_median_s | 5 | 0.001642 | 0.003700 | 0.005301 |
| nftables | ping_ipv4_mean_ms | 5 | 0.675000 | 0.853000 | 1.277000 |
| nftables | ping_ipv4_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |
| nftables | http_ipv6_median_s | 5 | 0.017674 | 0.024152 | 0.034342 |
| nftables | curl_ipv6_median_s | 5 | 0.002331 | 0.003533 | 0.004759 |
| nftables | ping_ipv6_mean_ms | 5 | 0.651000 | 0.850000 | 1.168000 |
| nftables | ping_ipv6_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |
| openflow | install_readback_s | 5 | 0.103844 | 0.119952 | 0.183356 |
| openflow | admission_to_service_s | 5 | 2.327882 | 2.349997 | 2.489278 |
| openflow | compile_s | 5 | 0.000394 | 0.000449 | 0.001486 |
| openflow | stage_setup_s | 5 | 0.025811 | 0.032692 | 0.051596 |
| openflow | render_s | 5 | 0.000306 | 0.000425 | 0.000590 |
| openflow | prepare_s | 5 | 0.159314 | 0.184195 | 0.286724 |
| openflow | http_ipv4_median_s | 5 | 0.012020 | 0.013671 | 0.025754 |
| openflow | curl_ipv4_median_s | 5 | 0.001781 | 0.002358 | 0.005076 |
| openflow | ping_ipv4_mean_ms | 5 | 0.618000 | 1.035000 | 1.234000 |
| openflow | ping_ipv4_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |
| openflow | http_ipv6_median_s | 5 | 0.012112 | 0.013304 | 0.023606 |
| openflow | curl_ipv6_median_s | 5 | 0.001963 | 0.002959 | 0.004284 |
| openflow | ping_ipv6_mean_ms | 5 | 0.598000 | 0.823000 | 1.157000 |
| openflow | ping_ipv6_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |

Units are in metric names: seconds (_s), milliseconds (_ms), or percent. HTTP request wall time includes curl process and namespace command overhead; curl time_total excludes process startup. Admission includes link-up, neighbour discovery/DAD and readiness polling. These are descriptive lab results, not hardware benchmarks or proof of superiority.
