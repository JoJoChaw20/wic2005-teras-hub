"""Acceptance driver executed inside this run's isolated container."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path("/tmp")
NODES = ("a1", "a2", "b1", "b2")
V4 = "10.3.1.20"
V6 = "fd00:4903:1::20"


def report(name, value):
    print(json.dumps({"check": name, "result": value}, sort_keys=True), flush=True)


def c4_state():
    token = (ROOT / "phase1a-token").read_text(encoding="ascii")
    request = Request("http://127.0.0.1:8767/state", headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def fingerprints(state):
    return {key: state[key] for key in ("intent_fingerprint", "observed_fingerprint", "in_sync")}


def network_equal(before, after):
    report("before_fingerprints", fingerprints(before))
    report("after_fingerprints", fingerprints(after))
    changes = [key for key in before["managed"].keys() | after["managed"].keys()
               if before["managed"].get(key) != after["managed"].get(key)]
    if changes:
        report("managed_field_differences", {key: [before["managed"].get(key), after["managed"].get(key)]
                                            for key in sorted(changes)})
    assert fingerprints(before) == fingerprints(after) and not changes


def monitor_path():
    paths = list(ROOT.glob("teras-c2-*/monitoring-*/status.json"))
    assert len(paths) == 1, paths
    return paths[0]


def snapshot():
    return json.loads(monitor_path().read_text(encoding="ascii"))


def wait_status(wanted):
    deadline = time.monotonic() + 22
    while time.monotonic() < deadline:
        row = snapshot()
        if row["status"] == wanted:
            return row
        if row["status"] == "failed":
            report("unexpected_failed_snapshot", row)
            raise AssertionError("monitor failed")
        time.sleep(0.05)
    raise AssertionError(f"missing {wanted} status")


def ns(pid):
    return os.readlink(f"/proc/{pid}/ns/net")


def command(*argv):
    start = time.monotonic()
    child = subprocess.run(argv, capture_output=True, text=True, timeout=15)
    return {"command": argv, "exit": child.returncode, "stdout": child.stdout,
            "stderr": child.stderr, "elapsed_ms": round((time.monotonic() - start) * 1000, 3)}


def inventory(row):
    pids = row["namespace_pids"]
    identities = {name: ns(pid) for name, pid in pids.items()}
    worker = ns(row["worker_pid"])
    listener_namespaces = [ns(pid) for pid in row["listener_pids"]]
    report("namespace_inventory", {"management": ns("self"), "endpoints": identities,
                                   "worker": worker, "listeners": listener_namespaces})
    assert len(set(identities.values())) == len(NODES)
    assert ns("self") not in identities.values() and worker == identities["a1"]
    assert listener_namespaces.count(identities["a2"]) == listener_namespaces.count(identities["b2"]) == 4
    for key in ("a2", "b2"):
        result = command("mnexec", "-a", str(pids[key]), "ss", "-ltnp")
        report(f"{key}_listeners", result)
        assert result["exit"] == 0
        for port in (8080, 8081):
            assert f"{V4}:{port}" in result["stdout"] and f"[{V6}]:{port}" in result["stdout"]
    return pids


def endpoint_network(pids):
    result = {}
    for name, pid in pids.items():
        commands = (("link", "show"), ("addr", "show"), ("-4", "route", "show", "table", "main"),
                    ("-6", "route", "show", "table", "main"))
        data = [command("mnexec", "-a", str(pid), "ip", "-j", *args) for args in commands]
        assert all(row["exit"] == 0 for row in data)
        links, addresses, v4, v6 = (json.loads(row["stdout"]) for row in data)
        assert {item["ifname"] for item in links} == {"lo", "eth0"}
        assert all(item.get("dst") != "default" and "gateway" not in item for item in v4 + v6)
        result[name] = {"links": [item["ifname"] for item in links],
                        "addresses": [entry["local"] for item in addresses for entry in item["addr_info"]],
                        "routes_v4": v4, "routes_v6": v6}
    return result


def direct_probes(pids):
    results = []
    for family, address in ((4, V4), (6, V6)):
        echo = command("mnexec", "-a", str(pids["a1"]), "ping", f"-{family}", "-n", "-c", "1",
                       "-W", "1", address)
        report(f"ipv{family}_icmp", echo)
        results.append(echo["exit"] == 0)
        host = address if family == 4 else f"[{address}]"
        for source, port, identity in (("a1", 8080, "a2"), ("a1", 8081, None),
                                       ("a2", 8081, "a2"), ("b1", 8080, "b2")):
            result = command("mnexec", "-a", str(pids[source]), "curl", "--noproxy", "*",
                             "-gfsS", "--max-time", "2", "--write-out", "\n%{http_code} %{time_total}\n",
                             f"http://{host}:{port}/")
            report(f"ipv{family}_{source}_{port}", result)
            expected = (result["exit"] == 28 and "000" in result["stdout"]) if identity is None else (
                result["exit"] == 0 and result["stdout"].splitlines()[0] == identity
            )
            results.append(expected)
    return all(results)


def validate_snapshot(row):
    assert row["status"] == "running" and len(row["observations"]) == 6
    assert time.monotonic_ns() < row["expires_monotonic_ns"]
    for obs in row["observations"]:
        assert (obs["lab_generation"], obs["worker_generation"]) == (row["lab_generation"], row["worker_generation"])
        assert obs["source"] == "a1" and obs["destination"] == "a2" and obs["tenant"] == "startup"
        if obs["port"] is None:
            assert obs["outcome"] == "success" and obs["rtt_ms"] is not None
        elif obs["port"] == 8080:
            assert obs["outcome"] == "success" and obs["connected"] and obs["identity"] == "a2"
        else:
            assert obs["outcome"] == "timeout" and obs["connected"] is False


def sample_cycles():
    deadline = time.monotonic() + 28
    seen = {}
    ages = []
    full = []
    while time.monotonic() < deadline:
        row = snapshot()
        if row["status"] != "running":
            report("unexpected_snapshot", row)
            raise AssertionError("monitor stopped during sampling")
        now = time.monotonic_ns()
        ages.append((now - min(obs["completed_monotonic_ns"] for obs in row["observations"])) / 1e6)
        for obs in row["observations"]:
            seen.setdefault(obs["sequence"], obs)
        full = [seq for seq in seen if seq % 6 == 1 and all(seq + n in seen for n in range(6))]
        if len(full) >= 4:
            break
        time.sleep(0.05)
    report("sequence_sample", list(seen.values()))
    assert len(full) >= 4
    assert set(seen) == set(range(min(seen), max(seen) + 1))
    timings = []
    for seq in sorted(full):
        completed = [seen[seq + n]["completed_monotonic_ns"] for n in range(6)]
        previous = seen.get(seq - 1)
        timings.append({"first_sequence": seq, "cycle_span_ms": (completed[-1] - completed[0]) / 1e6,
                        "start_to_start_ms": (seen[seq + 6]["completed_monotonic_ns"] - completed[0]) / 1e6
                        if seq + 6 in seen else None,
                        "completion_intervals_ms": ([(completed[0] - previous["completed_monotonic_ns"]) / 1e6]
                                                   if previous else [None]) +
                        [(b - a) / 1e6 for a, b in zip(completed, completed[1:])]})
    report("observed_timing", {"max_oldest_sample_age_ms": max(ages), "cycles": timings})
    assert max(ages) < 20_000


def operations():
    return sorted(path.name for path in (ROOT / "teras-c4/store/operations").glob("*.json"))


def normal():
    row = wait_status("running")
    report("baseline_snapshot", row)
    initial = c4_state()
    report("baseline_fingerprints", fingerprints(initial))
    assert initial["in_sync"] and len(operations()) == 1
    table = initial["managed"]["l1/flows/br-policy"]["table"]
    ipv6_service_flows = [line for line in table if any(
        f"cookie=0xc30000{rule:02x}0000" in line for rule in (20, 21)
    )]
    report("approved_ipv6_service_flows", ipv6_service_flows)
    assert len(ipv6_service_flows) == 2 and all("8080" in line for line in ipv6_service_flows)
    ns_pids = inventory(row)
    before_net = endpoint_network(ns_pids)
    report("endpoint_network_before", before_net)
    independent = direct_probes(ns_pids)
    later = snapshot()
    report("post_probe_snapshot", later)
    validate_snapshot(later)
    sample_cycles()
    after_net = endpoint_network(ns_pids)
    report("endpoint_network_after", after_net)
    assert before_net == after_net
    network_equal(initial, c4_state())
    report("operations_after_normal", operations())
    assert len(operations()) == 1 and independent


def failure(kind):
    row = wait_status("running")
    report("before_failure", row)
    validate_snapshot(row)
    before = c4_state()
    previous = operations()
    pid = row["worker_pid"] if kind == "worker" else row["listener_pids"][0]
    assert pid > 1
    expected_ns = row["namespace_pids"]["a1" if kind == "worker" else "a2"]
    assert ns(pid) == ns(expected_ns)
    start_ns = time.monotonic_ns()
    report("signal_owned_process", {"pid": pid, "signal": "SIGTERM", "kind": kind})
    os.kill(pid, signal.SIGTERM)
    failed = wait_status("failed")
    report("invalidation", {"elapsed_ms": (time.monotonic_ns() - start_ns) / 1e6, "snapshot": failed})
    assert failed["reason"] in (("worker_exited", "pipe_closed") if kind == "worker" else ("listener_exited",))
    assert failed["observations"] == [] and failed["expires_monotonic_ns"] is None
    if kind == "listener":
        local = command("mnexec", "-a", str(expected_ns), "curl", "--noproxy", "*",
                        "-fsS", "--max-time", "2", f"http://{V4}:8080/")
        report("a2_local_after_listener_exit", local)
        assert local["exit"] == 7
    network_equal(before, c4_state())
    report("operations_after_failure", operations())
    assert previous == operations() and not Path(f"/proc/{pid}").exists()


def restart():
    first = snapshot()
    report("first_snapshot_after_restart", first)
    good = wait_status("running")
    report("running_after_restart", good)
    validate_snapshot(good)
    assert c4_state()["in_sync"] and len(operations()) >= 1
    if first["observations"]:
        report("earliest_observed_sequence_after_restart", min(x["sequence"] for x in first["observations"]))


class FixtureNamespace:
    """Invoke C3's temporary service fixture in the separately started default C4 lab."""

    def __init__(self, pids, temp):
        from topology.c2_lab import load_plan
        self.pids = pids
        self.temp = Path(temp)
        self.plan = load_plan(Path("intent/teras-hub.yaml"))

    def spawn(self, node, args, log, env=None):
        with log.open("w") as output:
            return subprocess.Popen(["mnexec", "-a", str(self.pids[node]), *args],
                                    stdout=output, stderr=subprocess.STDOUT, env=env)

    def cmd(self, node, *args, check=True):
        value = subprocess.run(["mnexec", "-a", str(self.pids[node]), *args],
                               capture_output=True, text=True, timeout=10)
        if check and value.returncode:
            raise RuntimeError(value.stderr)
        return value.stdout


def default():
    from comparison.probes import http, ready, services
    assert not list(ROOT.glob("teras-c2-*/monitoring-*/status.json"))
    pids = {}
    for item in Path("/proc").iterdir():
        if not item.name.isdigit():
            continue
        try:
            args = (item / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        for name in NODES:
            if b"mininet:" + name.encode("ascii") in args:
                pids[name] = int(item.name)
    assert set(pids) == set(NODES), pids
    before = c4_state()
    with tempfile.TemporaryDirectory(prefix="phase1a-compat-") as path:
        lab = FixtureNamespace(pids, path)
        with services(lab):
            ready(lab)
            for source, identity in (("a1", "a2"), ("b1", "b2")):
                for address in (V4, V6):
                    result = http(lab, source, address)
                    report("default_temporary_fixture", [source, address, result])
                    assert result == identity
    network_equal(before, c4_state())


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode in ("worker", "listener"):
        failure(mode)
    else:
        {"normal": normal, "restart": restart, "default": default}[mode]()
