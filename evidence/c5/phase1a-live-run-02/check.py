"""Acceptance driver executed inside this run's isolated container."""

import json
import os
import signal
import stat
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


def process_status(pid):
    try:
        fields = (Path("/proc") / str(pid) / "status").read_text().splitlines()
    except (FileNotFoundError, ProcessLookupError):
        return None
    return {key: next((line.split(":", 1)[1].strip() for line in fields if line.startswith(key + ":")), None)
            for key in ("Name", "State", "PPid", "Umask")}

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


def operations():
    return sorted(path.name for path in (ROOT / "teras-c4/store/operations").glob("*.json"))


def startup():
    row = wait_status("running")
    report("baseline_snapshot", row)
    validate_snapshot(row)
    status = process_status(row["worker_pid"])
    c4_pid = int(status["PPid"])
    c4 = process_status(c4_pid)
    token = (ROOT / "phase1a-token").stat()
    report("startup_permissions", {"c4_pid": c4_pid, "c4_umask": c4["Umask"],
                                   "token_uid": token.st_uid, "token_gid": token.st_gid,
                                   "token_mode": f"{stat.S_IMODE(token.st_mode):04o}"})
    assert token.st_uid == os.geteuid() and stat.S_IMODE(token.st_mode) == 0o600
    zebras = command("pgrep", "-a", "zebra")
    report("running_zebra", zebras)
    assert zebras["exit"] == 0 and len(zebras["stdout"].splitlines()) == 5
    inventory(row)
    state = c4_state()
    report("baseline_fingerprints", fingerprints(state))
    assert state["in_sync"]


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
    assert later["last_sequence"] > row["last_sequence"]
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
    target = process_status(pid)
    owned = [row["worker_pid"], *row["listener_pids"]]
    c4_pid = int(target["PPid"])
    zebras = command("pgrep", "-x", "zebra")
    assert zebras["exit"] == 0
    unrelated = [*row["namespace_pids"].values(), c4_pid, *map(int, zebras["stdout"].split())]
    unrelated_before = {number: ns(number) for number in unrelated}
    assert all(int(process_status(number)["PPid"]) == c4_pid for number in owned)
    report("target_before_exit", {"pid": pid, "status": target,
                                  "worker_generation": row["worker_generation"],
                                  "lab_generation": row["lab_generation"]})
    start_ns = time.monotonic_ns()
    report("signal_owned_process", {"pid": pid, "signal": "SIGTERM", "kind": kind})
    os.kill(pid, signal.SIGTERM)
    invalidation = reaped = None
    observed_zombie = False
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        failed = snapshot()
        age = (time.monotonic_ns() - start_ns) / 1e6
        if invalidation is None and failed["status"] == "failed":
            invalidation = age
            report("invalidation", {"elapsed_ms": age, "snapshot": failed})
        status = process_status(pid)
        if status is None and reaped is None:
            reaped = age
        if status is not None and status["State"].startswith("Z"):
            observed_zombie = True
        if (invalidation is not None and reaped is not None and failed["worker_returncode"] is not None
                and None not in failed["listener_returncodes"]):
            break
        time.sleep(0.002)
    report("reaping", {"elapsed_ms": reaped, "pid": pid, "zombie_observed_before_reap": observed_zombie,
                       "process_after": process_status(pid), "snapshot": failed})
    assert invalidation is not None and invalidation < 1000
    assert reaped is not None and reaped < 1000
    assert failed["reason"] in (("worker_exited", "pipe_closed") if kind == "worker" else ("listener_exited",))
    assert failed["observations"] == [] and failed["expires_monotonic_ns"] is None
    assert failed["worker_returncode"] is not None and None not in failed["listener_returncodes"]
    assert not failed["cleanup_failed"] and all(process_status(number) is None for number in owned)
    if kind == "listener":
        assert failed["listener_returncodes"][0] == -signal.SIGTERM
    assert unrelated_before == {number: ns(number) for number in unrelated}
    report("unrelated_processes_still_running", unrelated_before)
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


def fixture_rejection():
    from comparison.probes import services
    row = wait_status("running")
    before = c4_state()
    def reject_spawn(*args, **kwargs):
        raise AssertionError("fixture attempted to spawn a process")
    with tempfile.TemporaryDirectory(prefix="phase1a-conflict-") as path:
        lab = FixtureNamespace(row["namespace_pids"], path)
        lab.spawn = reject_spawn
        try:
            with services(lab):
                raise AssertionError("fixture reused active monitoring listeners")
        except RuntimeError as error:
            assert "already has a listener on TCP 8080 or 8081" in str(error)
            report("fixture_rejected_before_spawn", str(error))
    after = wait_status("running")
    validate_snapshot(after)
    assert row["worker_pid"] == after["worker_pid"] and row["listener_pids"] == after["listener_pids"]
    network_equal(before, c4_state())
    report("persistent_processes_preserved", after["listener_pids"])


def watch_shutdown():
    path = monitor_path()
    row = snapshot()
    owned = [row["worker_pid"], *row["listener_pids"]]
    evidence = ROOT / "phase1a-shutdown.jsonl"
    end = time.monotonic() + 15
    previous = None
    with evidence.open("w", encoding="ascii", buffering=1) as output:
        while time.monotonic() < end:
            try:
                saved = json.loads(path.read_text(encoding="ascii"))
            except FileNotFoundError:
                saved = {}
            status = {"status": saved.get("status"), "reason": saved.get("reason"),
                      "worker_returncode": saved.get("worker_returncode"),
                      "listener_returncodes": saved.get("listener_returncodes"),
                      "live_or_zombie_pids": [pid for pid in owned if process_status(pid) is not None]}
            if status != previous:
                output.write(json.dumps(status) + "\n")
                os.fsync(output.fileno())
                previous = status
            if not saved and not status["live_or_zombie_pids"]:
                return
            time.sleep(0.001)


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
        {"startup": startup, "normal": normal, "restart": restart, "default": default,
         "fixture_rejection": fixture_rejection, "watch_shutdown": watch_shutdown}[mode]()
