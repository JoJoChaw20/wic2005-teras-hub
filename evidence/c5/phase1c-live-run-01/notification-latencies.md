# Measured notification latencies

Times are measured from the start of the test action or fixture selection on the same host. Prometheus and Grafana states were polled, so the first observed transition is an upper bound on the actual evaluation time. Webhook receipt timestamps come from the local receiver. Each per-case timing file preserves the absolute timestamps in UTC. Grafana uses a 30 s pending period and 10 s evaluation interval. Prometheus scrapes and evaluates every 5 s. Notification grouping is configured for 5 s initially and a 30 s group interval. Actual end-to-end times include scrape alignment, evaluation alignment, notification scheduling, and lab restart time where applicable.

| Evidence | Case | First bad value | Pending | Firing | Firing received | Inactive after restore | Resolution received |
|---|---|---:|---:|---:|---:|---:|---:|
| Genuine live | worker | 4.9 s | 21.1 s | 51.0 s | 55.3 s | 37.4 s | 61.9 s |
| Genuine live | listener | 5.6 s | 16.3 s | 45.4 s | 50.4 s | 40.3 s | 55.3 s |
| Genuine live | abrupt | 15.6 s | 31.7 s | 61.4 s | 66.0 s | 35.5 s | 59.5 s |
| Genuine live | exporter | 1.2 s | 13.4 s | 43.5 s | 56.2 s | 17.4 s | 29.8 s |
| Synthetic | malformed | 1.6 s | 7.9 s | 38.4 s | 58.9 s | 17.7 s | 28.9 s |
| Synthetic | service | 13.2 s | 19.5 s | 50.0 s | 49.2 s | 18.8 s | 28.8 s |
| Synthetic | policy | 13.0 s | 17.3 s | 47.8 s | 47.1 s | 19.8 s | 29.1 s |
| Synthetic | identity | 14.1 s | 17.3 s | 47.9 s | 47.1 s | 19.6 s | 28.9 s |
