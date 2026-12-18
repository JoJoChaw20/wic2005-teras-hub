"""Measure Grafana fault transitions with a separate synthetic fixture stack."""
import os
import sys
import time
from pathlib import Path

import acceptance as a

a.PROJECT = "teras-phase1c-synthetic-6e3c97"
a.COMPOSE[2] = a.PROJECT
a.URL = "http://127.0.0.1:3301"
a.PASSWORD = Path(os.environ["C5_GRAFANA_PASSWORD_FILE"])
fixture = a.PROJECT + "-fixture"


def mode(value):
    a.body("exec", fixture, "sh", "-c", 'printf "%s" "$1" > /tmp/phase1c-fixture-next && '
           'mv /tmp/phase1c-fixture-next /tmp/phase1c-fixture-mode', "fixture", value)


def rules():
    return {rule["name"]: rule for group in a.alerts() for rule in group["rules"]}


def run():
    a.wait(a.healthy, 90)
    malformed_only = len(sys.argv) > 1 and sys.argv[1] == "malformed-only"
    evidence_prefix = "synthetic-retest-" if malformed_only else "synthetic-"
    observed = {}
    fail_closed_cases = (("missing", -1), ("stale", -1), ("other-generation", -1), ("bad-mode", 0))
    for name, expected in () if malformed_only else fail_closed_cases:
        mode(name)
        def unavailable():
            up = a.value('up{job="teras-live"}')
            collector = a.value("teras_live_collector_up")
            history = a.value("teras_live_history_valid")
            staleness = a.q('teras_probe_result_stale')
            return {"scrape_up": up, "collector_up": collector, "history_valid": history,
                    "stale": staleness} if up == 1 and collector == 0 and history == expected else None
        observed[name] = a.wait(unavailable, 45)
        mode("healthy")
        a.wait(a.healthy, 45)
    if observed:
        a.write("synthetic-fail-closed", observed)
    alert_cases = (
        ("malformed", "Live history invalid"),
        ("service", "Live TCP 8080 service degraded"),
        ("policy", "Live TCP 8081 unexpectedly open"),
        ("identity", "Live endpoint identity mismatch"),
    )
    for kind, title in alert_cases[:1] if malformed_only else alert_cases:
        a.wait(lambda: all(rule["state"] == "inactive" for rule in rules().values()), 120)
        print("Starting synthetic", kind, flush=True)
        timestamps = {"failure_selected": a.now()}
        polls = []
        first = len(a.receipts())
        mode(kind)

        def poll_firing():
            all_rules = rules()
            state = all_rules[title]["state"]
            times = a.now()
            signals = a.q('{__name__=~"teras:live_.*"}')
            polls.append({"at": times, "state": state, "signals": signals})
            if any(float(s["value"][1]) for s in signals):
                timestamps.setdefault("first_bad_signal_seen", times)
            if state == "pending":
                timestamps.setdefault("pending_seen", times)
            elif state == "firing":
                timestamps.setdefault("firing_seen", times)
                receipts = [r for r in a.receipts()[first:] if r["reason"] == "webhook_firing"]
                if receipts:
                    timestamps["firing_webhook_received"] = receipts[0]["timestamp"]
                    return True
            return False

        def poll_resolution():
            at = a.now()
            state = rules()[title]["state"]
            polls.append({"at": at, "state": state})
            if state == "inactive" and a.healthy():
                timestamps.setdefault("inactive_seen", at)
                receipts = [r for r in a.receipts()[first:] if r["reason"] == "webhook_resolved"]
                if receipts:
                    timestamps["resolved_webhook_received"] = receipts[-1]["timestamp"]
                    return True
            return False

        try:
            a.wait(poll_firing, 105)
            assert "pending_seen" in timestamps
            timestamps["restored_fixture_selected"] = a.now()
            mode("healthy")
            a.wait(poll_resolution, 120)
            print("Verified synthetic", kind, flush=True)
        finally:
            a.write(evidence_prefix + kind + "-timing", timestamps)
            a.write(evidence_prefix + kind + "-state-polls", polls)
            a.write(evidence_prefix + kind + "-webhook-receipts", a.receipts()[first:])


if __name__ == "__main__":
    run()
