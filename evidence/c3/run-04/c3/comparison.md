Paired descriptive comparison; assess correctness and upkeep alongside these metrics.

| Backend | Metric | Trials | Min | Median | Max |
|---|---|---:|---:|---:|---:|
| nftables | install_readback_s | 5 | 0.106144 | 0.146418 | 0.246577 |
| nftables | admission_to_service_s | 5 | 2.342097 | 2.366331 | 2.436357 |
| nftables | compile_s | 5 | 0.000859 | 0.000949 | 0.001468 |
| nftables | stage_setup_s | 5 | 0.106206 | 0.120553 | 0.194651 |
| nftables | render_s | 5 | 0.000442 | 0.000690 | 0.001047 |
| nftables | prepare_s | 5 | 0.258087 | 0.310635 | 0.525601 |
| nftables | http_ipv4_median_s | 5 | 0.015878 | 0.017834 | 0.064688 |
| nftables | curl_ipv4_median_s | 5 | 0.002146 | 0.002531 | 0.010377 |
| nftables | ping_ipv4_mean_ms | 5 | 0.629000 | 0.746000 | 1.362000 |
| nftables | ping_ipv4_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |
| nftables | http_ipv6_median_s | 5 | 0.017409 | 0.017767 | 0.026659 |
| nftables | curl_ipv6_median_s | 5 | 0.002242 | 0.002543 | 0.003950 |
| nftables | ping_ipv6_mean_ms | 5 | 0.623000 | 0.820000 | 1.009000 |
| nftables | ping_ipv6_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |
| openflow | install_readback_s | 5 | 0.104813 | 0.136270 | 0.158064 |
| openflow | admission_to_service_s | 5 | 2.353391 | 2.393038 | 2.409096 |
| openflow | compile_s | 5 | 0.000462 | 0.000566 | 0.000901 |
| openflow | stage_setup_s | 5 | 0.034227 | 0.038591 | 0.048204 |
| openflow | render_s | 5 | 0.000322 | 0.000475 | 0.000645 |
| openflow | prepare_s | 5 | 0.175530 | 0.214411 | 0.245541 |
| openflow | http_ipv4_median_s | 5 | 0.014031 | 0.018676 | 0.024625 |
| openflow | curl_ipv4_median_s | 5 | 0.002123 | 0.003246 | 0.003779 |
| openflow | ping_ipv4_mean_ms | 5 | 0.810000 | 0.850000 | 0.943000 |
| openflow | ping_ipv4_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |
| openflow | http_ipv6_median_s | 5 | 0.016413 | 0.019192 | 0.028516 |
| openflow | curl_ipv6_median_s | 5 | 0.002593 | 0.003403 | 0.005654 |
| openflow | ping_ipv6_mean_ms | 5 | 0.727000 | 0.804000 | 2.896000 |
| openflow | ping_ipv6_loss_percent | 5 | 0.000000 | 0.000000 | 0.000000 |

Units are in metric names: seconds (_s), milliseconds (_ms), or percent. HTTP request wall time includes curl process and namespace command overhead; curl time_total excludes process startup. Admission includes link-up, neighbour discovery/DAD and readiness polling. These are descriptive lab results, not hardware benchmarks or proof of superiority.
