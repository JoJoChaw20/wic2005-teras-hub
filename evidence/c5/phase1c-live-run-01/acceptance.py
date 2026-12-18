"""Capture monitored values from the dedicated Phase 1C acceptance stack."""
import base64
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from http.client import RemoteDisconnected
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

OUT = Path(__file__).parent
PROJECT = "teras-phase1c-accept01-6e3c97"
LAB = PROJECT + "-lab"
COMPOSE = ["compose", "-p", PROJECT, "-f", "monitoring/docker-compose.live.yml"]
URL = "http://127.0.0.1:3300"
PASSWORD = Path(".cache", PROJECT, "grafana-password")
QUERY = "/api/datasources/proxy/uid/teras-prometheus/api/v1/"


def docker(*args, check=True):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8")
    if check:
        result.check_returncode()
    return result


def body(*args):
    return docker(*args).stdout.strip()


def api(path, auth=True):
    headers = {}
    if auth:
        basic = base64.b64encode(b"teras-admin:" + PASSWORD.read_bytes()).decode("ascii")
        headers["Authorization"] = "Basic " + basic
    with urlopen(Request(URL + path, headers=headers), timeout=8) as response:
        return json.load(response)


def q(expression):
    result = api(QUERY + "query?" + urlencode({"query": expression}))
    assert result["status"] == "success", result
    return result["data"]["result"]


def value(expression):
    rows = q(expression)
    return float(rows[0]["value"][1]) if len(rows) == 1 else math.nan


def snapshot():
    return json.loads(body("exec", LAB, "cat", "/monitor/status.json"))


def write(name, value):
    (OUT / (name + ".json")).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def now():
    return datetime.now(timezone.utc).isoformat()


def wait(predicate, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            result = predicate()
        except (URLError, RemoteDisconnected, TimeoutError):
            result = None
        if result:
            return result
        time.sleep(1)
    raise AssertionError("Timed out waiting for " + predicate.__name__)


def healthy():
    return value('up{job="teras-live"}') == value("teras_live_collector_up") == 1


def alerts():
    return api("/api/prometheus/grafana/api/v1/rules")["data"]["groups"]


def receipts():
    result = docker(*COMPOSE, "exec", "-T", "notifications", "cat", "/tmp/alerts.jsonl", check=False)
    return [json.loads(line) for line in result.stdout.splitlines()]


def labels(rows):
    return {json.dumps(row["metric"], sort_keys=True) for row in rows}


def metrics():
    return q('{job="teras-live",__name__=~"teras_(probe|live)_.*"}')


def compare(candidate, rows):
    indexed = {}
    for row in rows:
        metric = row["metric"]
        key = (metric["__name__"], metric.get("family"), metric.get("probe"), metric.get("port"))
        indexed[key] = float(row["value"][1])
    entries = candidate["history"]["entries"]
    for family in ("ipv4", "ipv6"):
        for probe, port in (("icmp", ""), ("tcp", "8080"), ("tcp", "8081")):
            timestamp = indexed["teras_probe_result_timestamp_seconds", family, probe, port or None]
            match = [entry for entry in entries if entry["family"] == int(family[-1])
                     and str(entry["port"] or "") == port
                     and abs(entry["completed_unix_ns"] / 1e9 - timestamp) < 0.00001]
            if len(match) != 1:
                return None
            entry = match[0]
            if probe == "icmp":
                assert entry["outcome"] == "success"
                assert indexed["teras_probe_link_up", family, None, None] == 1
                assert math.isclose(indexed["teras_probe_rtt_milliseconds", family, None, None], entry["rtt_ms"])
            elif port == "8080":
                assert entry["connected"] and entry["identity"] == "a2"
                assert indexed["teras_probe_tcp_up", family, None, port] == 1
                assert indexed["teras_live_service_up", family, None, port] == 1
                assert indexed["teras_live_endpoint_identity", family, None, port] == 1
            else:
                assert entry["outcome"] == "timeout" and entry["connected"] is False
                assert indexed["teras_probe_tcp_up", family, None, port] == 0
                assert indexed["teras_live_policy_denial", family, None, port] == 1
            assert indexed["teras_probe_result_stale", family, probe, port or None] == 0
            assert 0 <= indexed["teras_live_observation_age_seconds", family, probe, port or None] <= 20
    return True


def baseline():
    wait(healthy)
    try:
        api("/api/dashboards/uid/teras-c5-live", auth=False)
    except HTTPError as error:
        assert error.code == 401
    else:
        raise AssertionError("Anonymous access succeeded")
    write("grafana-dashboard-provisioned", api("/api/dashboards/uid/teras-c5-live"))
    rules = api("/api/v1/provisioning/alert-rules")
    assert len(rules) == 6
    write("grafana-alert-definitions", rules)
    write("grafana-contact-points", api("/api/v1/provisioning/contact-points"))
    write("grafana-healthy-alert-state", alerts())
    write("prometheus-targets", api(QUERY + "targets"))
    write("prometheus-rules", api(QUERY + "rules"))
    def revision():
        rows = metrics()
        current = snapshot()
        if compare(current, rows):
            return current, rows
        return None
    current, rows = wait(revision, 20)
    assert not any("loss" in row["metric"]["__name__"] for row in rows)
    write("live-coherent-snapshot", current)
    write("live-coherent-prometheus-values", rows)
    signals = q('{__name__=~"teras:live_.*"}')
    assert len(signals) == 6 and all(float(s["value"][1]) == 0 for s in signals)
    write("live-healthy-alert-signals", signals)
    assert len(current["history"]["entries"]) == 96 and current["history"]["evicted_through_sequence"] > 0
    print("Genuine metrics matched timestamped observations. Healthy rules and bounded retention verified.")


def state():
    source = "/lab/evidence/c5/phase1c-live-run-01/lab-check.py"
    return json.loads(body("exec", "-e", "PYTHONPATH=/lab", LAB, "python3", "-B", source, "state"))


def owned():
    assert body("inspect", "--format", '{{index .Config.Labels "org.teras-hub.acceptance"}}', LAB) == LAB


def isolation():
    ids = [LAB] + [body(*COMPOSE, "ps", "-q", service)
                   for service in ("exporter", "prometheus", "grafana", "notifications")]
    inspected = json.loads(body("inspect", *ids))
    entries = {}
    for row in inspected:
        host = row["HostConfig"]
        net = row["NetworkSettings"]
        service = row["Config"]["Labels"].get("com.docker.compose.service", "c4")
        namespaces = body("exec", row["Id"], "readlink", "/proc/self/ns/net")
        mounts = [{"destination": m["Destination"], "read_write": m["RW"]} for m in row["Mounts"]]
        entries[service] = {"privileged": host["Privileged"], "pid_mode": host["PidMode"],
                            "network_mode": host["NetworkMode"], "namespace": namespaces,
                            "networks": sorted(net["Networks"]), "ports": host["PortBindings"],
                            "cap_drop": host["CapDrop"], "mounts": mounts}
        assert not any("docker.sock" in m["destination"] for m in mounts)
        if service != "c4":
            assert not host["Privileged"] and host["CapDrop"] == ["ALL"]
            assert host["NetworkMode"] != "host"
        if service != "grafana":
            assert not host["PortBindings"]
    assert entries["c4"]["network_mode"] == "none" and not entries["c4"]["pid_mode"]
    assert entries["exporter"]["networks"] == entries["prometheus"]["networks"] == [PROJECT + "_management"]
    assert sorted(entries["grafana"]["networks"]) == [PROJECT + "_dashboard", PROJECT + "_management"]
    assert entries["grafana"]["ports"] == {"3000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "3300"}]}
    assert entries["notifications"]["namespace"] == entries["grafana"]["namespace"] != entries["c4"]["namespace"]
    assert entries["notifications"]["network_mode"].startswith("container:")
    assert entries["exporter"]["mounts"] == [{"destination": "/monitor", "read_write": False}]
    listener = body(*COMPOSE, "exec", "-T", "notifications", "cat", "/proc/net/tcp")
    assert any(line.split()[1] == "0100007F:2694" for line in listener.splitlines()[1:])
    write("runtime-isolation", {"containers": entries, "webhook_tcp_sockets": listener})
    first = snapshot()
    competitor = ("from pathlib import Path\nfrom monitoring.live_share import snapshot_share\n"
                  "try:\n    with snapshot_share(Path('/monitor')):\n        raise AssertionError('lock granted')\n"
                  "except BlockingIOError:\n    print('Second writer rejected by flock')\n")
    attempt = body("exec", "-e", "PYTHONPATH=/lab", LAB, "python3", "-B", "-c", competitor)
    assert attempt == "Second writer rejected by flock"
    def advanced():
        next_snapshot = snapshot()
        return next_snapshot if next_snapshot["last_sequence"] > first["last_sequence"] else None
    later = wait(advanced, 20)
    assert first["lab_generation"] == later["lab_generation"] and healthy()
    write("writer-lock", {"result": attempt, "sequence_before": first["last_sequence"],
                          "sequence_after": later["last_sequence"], "lab_generation": first["lab_generation"]})
    print("Dedicated runtime, read-only snapshot mount and writer contention verified.")


def repetition():
    series = q('teras_probe_result_timestamp_seconds{job="teras-live"}[15m]')
    observations = []
    for row in series:
        for left, right in zip(row["values"], row["values"][1:]):
            delta = right[0] - left[0]
            if 4 < delta < 6 and left[1] == right[1] and math.isfinite(float(left[1])):
                observations.append({"labels": row["metric"], "first_scrape": left,
                                     "second_scrape": right, "scrape_delta_seconds": delta})
    write("repeated-live-scrapes", {"matching_pairs": observations, "raw_prometheus_series": series})
    assert observations, "No adjacent scrapes exposed the same completed observation"
    print("Same completed observation appeared in", len(observations), "adjacent scrape pairs.")


def diagnostic():
    write("live-diagnostic", {"rules": alerts(), "receipts": receipts(),
                              "signals": q('{__name__=~"teras:live_.*"}')})


def abrupt_proof():
    saved = json.loads((OUT / "live-abrupt-before-snapshot.json").read_text())
    timing = json.loads((OUT / "live-abrupt-timing.json").read_text())
    starts = datetime.fromisoformat(timing["failure_command_started"]).timestamp()
    ends = datetime.fromisoformat(timing["restart_started"]).timestamp()
    entry = saved["observations"][0]
    expiry = (entry["completed_unix_ns"] + saved["expires_monotonic_ns"]
              - entry["completed_monotonic_ns"]) / 1e9
    series = q('teras_live_collector_up{job="teras-live"}[20m]')
    points = [point for row in series for point in row["values"] if starts <= point[0] < ends]
    last_good = max((point[0] for point in points if point[1] == "1"), default=None)
    first_bad = min(point[0] for point in points if point[1] == "0")
    write("live-abrupt-expiry-proof", {"expiry_from_snapshot_unix": expiry,
          "last_healthy_scrape_unix": last_good, "first_unhealthy_scrape_unix": first_bad,
          "first_unhealthy_minus_expiry_seconds": first_bad - expiry, "scrapes": points})
    # The capture immediately preceding the kill may be up to one revision earlier.
    # Confirm the last good scrape was still within the documented 20-second ceiling
    # measured conservatively from the completion of the Docker kill.
    kill = datetime.fromisoformat(timing["failure_command_completed"]).timestamp()
    assert last_good is None or last_good <= kill + 20
    assert first_bad <= kill + 25


def atomic():
    wait(healthy)
    query = ("import json, os; "
             "stream=open('/monitor/status.json'); "
             "raw=json.load(stream); "
             "print(json.dumps({'sequence':raw['last_sequence'],"
             "'generation':raw['lab_generation'],'inode':os.fstat(stream.fileno()).st_ino}))")

    def displayed():
        return json.loads(body(*COMPOSE, "exec", "-T", "exporter", "python", "-c", query))

    initial = displayed()

    def changed():
        update = displayed()
        if (update["generation"] == initial["generation"]
                and update["sequence"] > initial["sequence"] and update["inode"] != initial["inode"]):
            return update
        return None

    updated = wait(changed, 20)
    write("live-atomic-replacement", {"before": initial, "after": updated})
    assert initial["inode"] != updated["inode"]


def monitor_case(kind, down, restore, target, expected_up, reference=None, screenshots=False):
    initial_receipts = len(receipts())
    records = []
    times = {"failure_command_started": now()}
    down()
    times["failure_command_completed"] = now()
    end = time.monotonic() + 120
    fired = False
    while time.monotonic() < end:
        at = now()
        scrape = value('up{job="teras-live"}')
        collector = value("teras_live_collector_up")
        current = next(rule for group in alerts() for rule in group["rules"] if rule["name"] == target)
        status = current["state"]
        records.append({"at": at, "scrape": scrape, "collector": collector, "state": status,
                        "grafana_last_evaluation": current.get("lastEvaluation")})
        if scrape == expected_up and (expected_up == 0 or collector == 0):
            times.setdefault("first_bad_prometheus_sample_seen", at)
        if status == "pending":
            times.setdefault("pending_seen", at)
        if status == "firing":
            times.setdefault("firing_seen", at)
        firing = [item for item in receipts()[initial_receipts:] if item["reason"] == "webhook_firing"]
        if firing and status == "firing":
            times["firing_webhook_received"] = firing[0]["timestamp"]
            fired = True
            break
        time.sleep(0.8)
    try:
        assert fired and "pending_seen" in times and "first_bad_prometheus_sample_seen" in times
        signals = q('{__name__=~"teras:live_.*"}')
        assert sum(float(s["value"][1]) for s in signals) == 1
        write("live-" + kind + "-firing-signals", signals)
        failed_metrics = metrics()
        if expected_up == 1:
            stale = [r for r in failed_metrics if r["metric"]["__name__"] == "teras_probe_result_stale"]
            service = [r for r in failed_metrics if r["metric"]["__name__"] == "teras_live_service_up"]
            assert len(stale) == 6 and all(float(r["value"][1]) == 1 for r in stale)
            assert len(service) == 2 and all(float(r["value"][1]) == -1 for r in service)
        write("live-" + kind + "-firing-metrics", failed_metrics)
        if kind in ("worker", "listener"):
            failed = snapshot()
            assert failed["status"] == "failed" and not failed["observations"] and not failed["history"]["valid"]
            expected_reasons = ("worker_exited", "pipe_closed") if kind == "worker" else ("listener_exited",)
            assert failed["reason"] in expected_reasons
            assert failed["worker_returncode"] is not None and None not in failed["listener_returncodes"]
            assert state() == reference
            write("live-" + kind + "-failed-snapshot", failed)
            write("live-" + kind + "-managed-state", state())
        if screenshots:
            result = subprocess.run([sys.executable, "-B", str(OUT / "browser.py"), "failure"],
                                    capture_output=True, text=True)
            write("browser-failure-result", {"returncode": result.returncode, "stderr": result.stderr})
        times["restart_started"] = now()
        restore()
        times["restart_command_completed"] = now()
        end = time.monotonic() + 150
        resolved = False
        while time.monotonic() < end:
            at = now()
            recovered = healthy()
            current = next(rule for group in alerts() for rule in group["rules"] if rule["name"] == target)
            status = current["state"]
            records.append({"at": at, "healthy": recovered, "state": status,
                            "grafana_last_evaluation": current.get("lastEvaluation")})
            if recovered:
                times.setdefault("first_healthy_after_restart", at)
            if recovered and status == "inactive":
                times.setdefault("inactive_seen", at)
            delivered = [item for item in receipts()[initial_receipts:] if item["reason"] == "webhook_resolved"]
            if delivered and recovered and status == "inactive":
                times["resolved_webhook_received"] = delivered[-1]["timestamp"]
                resolved = True
                break
            time.sleep(0.8)
        assert resolved
    finally:
        write("live-" + kind + "-timing", times)
        write("live-" + kind + "-state-polls", records)
        write("live-" + kind + "-webhook-receipts", receipts()[initial_receipts:])


def lifecycle():
    owned()
    assert healthy()
    origin = state()
    write("live-managed-state-before", origin)
    original_labels = labels(metrics())
    for kind in ("worker", "listener", "abrupt", "exporter"):
        print("Starting live case", kind, flush=True)
        before = state()
        old = snapshot()
        write("live-" + kind + "-before-snapshot", old)

        def down():
            if kind in ("worker", "listener"):
                pid = old["worker_pid"] if kind == "worker" else old["listener_pids"][0]
                endpoint = "a1" if kind == "worker" else "a2"
                assert pid > 1
                namespace = body("exec", LAB, "readlink", f"/proc/{pid}/ns/net")
                assert namespace == body("exec", LAB, "readlink", f'/proc/{old["namespace_pids"][endpoint]}/ns/net')
                body("exec", LAB, "kill", "-TERM", str(pid))
            elif kind == "abrupt":
                body("kill", "--signal", "KILL", LAB)
            else:
                body(*COMPOSE, "stop", "exporter")

        def restore():
            if kind in ("worker", "listener"):
                body("restart", "--timeout", "30", LAB)
            elif kind == "abrupt":
                body("start", LAB)
            else:
                body(*COMPOSE, "start", "exporter")

        target = ("Live exporter unavailable" if kind == "exporter"
                  else "Live collector unavailable or stale")
        monitor_case(kind, down, restore, target, int(kind != "exporter"), before, kind == "worker")
        current = snapshot()
        repaired = state()
        assert current["status"] == "running" and repaired["in_sync"]
        assert repaired["fingerprints"] == origin["fingerprints"] and repaired["endpoints"] == origin["endpoints"]
        assert labels(metrics()) == original_labels
        if kind != "exporter":
            for generation in ("lab_generation", "worker_generation"):
                assert current[generation] != old[generation]
        else:
            assert repaired == before
        write("live-" + kind + "-after-snapshot", current)
        write("live-" + kind + "-after-managed-state", repaired)
        print("Verified live case", kind, flush=True)
        if kind == "worker":
            result = subprocess.run([sys.executable, "-B", str(OUT / "browser.py"), "restored"],
                                    capture_output=True, text=True)
            write("browser-restored-result", {"returncode": result.returncode, "stderr": result.stderr})


if __name__ == "__main__":
    globals()[sys.argv[1]]()


