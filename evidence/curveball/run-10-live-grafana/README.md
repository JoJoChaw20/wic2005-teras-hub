# Live Grafana transition run (run 10)

This run connected real C4 research observations to the deployed
exporter, Prometheus and Grafana. It demonstrated Up, an initial Down result,
recovery and Unknown, and both alert rules became active.

The capture records the aggregate transition after the first family reported
Down while the other family was still in its polling interval. The exact
per-family Down acceptance and raw values are recorded in
[`run-11-live-grafana`](../run-11-live-grafana/README.md).

Use run 11 for the strict live Grafana acceptance result.
