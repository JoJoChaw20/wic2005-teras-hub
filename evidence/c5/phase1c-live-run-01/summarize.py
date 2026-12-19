"""Summarize measured end-to-end alert latency from preserved receipt timestamps."""
import json
from datetime import datetime
from pathlib import Path

root = Path(__file__).parent


def seconds(data, start, end):
    if start not in data or end not in data:
        return "—"
    return f"{(datetime.fromisoformat(data[end]) - datetime.fromisoformat(data[start])).total_seconds():.1f} s"


rows = []
for category, checks in (("Genuine live", ("worker", "listener", "abrupt", "exporter")),
                         ("Synthetic", ("malformed", "service", "policy", "identity"))):
    for case in checks:
        filename = root / f"{'live' if category == 'Genuine live' else 'synthetic'}-{case}-timing.json"
        revised = root / "synthetic-retest-malformed-timing.json"
        if case == "malformed" and revised.exists():
            filename = revised
        if not filename.exists():
            continue
        data = json.loads(filename.read_text(encoding="utf-8"))
        live = category == "Genuine live"
        failure = "failure_command_started" if live else "failure_selected"
        restored = "restart_started" if live else "restored_fixture_selected"
        bad = "first_bad_prometheus_sample_seen" if live else "first_bad_signal_seen"
        cells = [category, case, seconds(data, failure, bad), seconds(data, failure, "pending_seen"),
                 seconds(data, failure, "firing_seen"), seconds(data, failure, "firing_webhook_received"),
                 seconds(data, restored, "inactive_seen"), seconds(data, restored, "resolved_webhook_received")]
        rows.append("| " + " | ".join(cells) + " |")
header = """# Measured notification latencies

Times are measured from the start of the test action or fixture selection on the same host. Prometheus and Grafana states were polled, so the first observed transition is an upper bound on the actual evaluation time. Webhook receipt timestamps come from the local receiver. Each per-case timing file preserves the absolute timestamps in UTC. Grafana uses a 30 s pending period and 10 s evaluation interval. Prometheus scrapes and evaluates every 5 s. Notification grouping is configured for 5 s initially and a 30 s group interval. Actual end-to-end times include scrape alignment, evaluation alignment, notification scheduling, and lab restart time where applicable.

| Evidence | Case | First bad value | Pending | Firing | Firing received | Inactive after restore | Resolution received |
|---|---|---:|---:|---:|---:|---:|---:|
"""
(root / "notification-latencies.md").write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
