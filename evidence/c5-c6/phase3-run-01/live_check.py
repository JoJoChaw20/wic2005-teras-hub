"""Controlled Phase 3 checks. Only the operator's empty plan is applied."""

import hashlib
import http.client
import json
import os
import runpy
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


PRIVATE = Path("/tmp/teras-phase2a")
SNAPSHOT = Path("/monitor/status.json")
FILES = Path("/tmp/teras-phase3-reader")
OUTPUT = Path("/tmp/phase3-before.json")
REF = runpy.run_path("/lab/evidence/c5/phase1a-live-run-02/check.py")
READER = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
          "--no-new-privs", "--bounding-set=-all"]


def request(path, actor, data=None):
    token = (PRIVATE / actor).read_text("ascii")
    conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=30)
    try:
        conn.request("GET" if data is None else "POST", path, None if data is None else json.dumps(data),
                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read()
        assert token.encode() not in raw and response.status == 200, response.status
        return json.loads(raw)
    finally:
        conn.close()


def record(check, **fields):
    print(json.dumps(dict(check=check, **fields)), flush=True)


def observer(*options, polls=1):
    cmd = READER + ["python3", "-B", "-m", "recovery.live_observer", "--observation-only",
                    "--token-file", str(FILES / "recovery"), "--polls", str(polls), *options]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=45)
    output = [json.loads(line) for line in result.stdout.splitlines()]
    assert output and all(row["mode"] == "observation_only" and row["eligible_failures"] == 0
                          and row["mutation_submitted"] is False and row["operation_executed"] is False
                          for row in output)
    return output


def check_reason(reason, *options):
    output = observer(*options)
    assert output[-1]["reason"] == reason, output
    record(reason, decisions=output)


def report():
    return json.loads(SNAPSHOT.read_text("ascii"))


def read_state():
    state = request("/state", "operator")
    assert state["in_sync"]
    return {key: state[key] for key in ("intent_fingerprint", "observed_fingerprint")}


def counters():
    with sqlite3.connect((PRIVATE / "store/protected-recovery/operations.sqlite").as_uri() + "?mode=ro",
                         uri=True) as db:
        protected = db.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
    return dict(managed_writes=len((PRIVATE / "managed-write-attempts").read_bytes().splitlines()),
                protected_operations=protected,
                operator_operations={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in (PRIVATE / "store/operations").glob("*.json")})


def save_snapshot(name, raw):
    path = FILES / name
    path.write_bytes(raw)
    os.chown(path, 0, 65534)
    path.chmod(0o640)
    return str(path)


def healthy():
    state = read_state()
    decisions = observer(polls=9)
    matches = [row for row in decisions if row["reason"] == "healthy"]
    assert len(matches) == 1, decisions
    for key, value in state.items():
        assert matches[0][key] == value
    assert matches[0]["attested_through_sequence"] > 0
    protected = request("/recovery/state", "recovery")
    assert protected["scope"] == "in_sync" and protected["admission_enabled"] is False
    assert protected["admission_reason"] == "recovery_disabled"
    monitoring = protected["monitoring"]["observations"]
    assert len(monitoring) == 6
    assert all(row["outcome"] == ("timeout" if row["probe"].endswith("8081") else "success")
               for row in monitoring)
    assert all(row["identity"] == "a2" for row in monitoring if row["probe"].endswith("8080"))
    record("genuine_dual_stack", decisions=decisions, observations=monitoring,
           admission_reason=protected["admission_reason"])
    return matches[0]


if sys.argv[1] == "first":
    previous = read_state()
    start_count = counters()
    assert start_count["managed_writes"] > 0 and start_count["protected_operations"] == 0
    endpoints = REF["endpoint_network"](report()["namespace_pids"])
    subprocess.run(READER + ["sh", "-ec",
                             'test ! -r /tmp/teras-phase2a/operator && test -r /tmp/teras-phase3-reader/recovery'
                             ' && test ! -w /monitor/status.json && grep -q "^CapEff:[[:space:]]*0000000000000000"'
                             ' /proc/self/status'], check=True)
    plan = request("/plan", "operator", {"intent": "baseline"})
    assert plan["changes"] == []
    apply = request("/apply", "operator", {"plan_id": plan["id"]})
    assert apply["write_count"] == 0 and apply["status"] == "succeeded"
    record("operator_noop", writes=apply["write_count"])
    after_noop = counters()
    raw = SNAPSHOT.read_bytes()
    stale = save_snapshot("stale.json", raw)
    invalid = save_snapshot("invalid.json", raw[: len(raw) // 2])
    initial = healthy()
    check_reason("monitoring_unavailable", "--snapshot", str(FILES / "missing.json"))
    check_reason("invalid_history", "--snapshot", invalid)
    check_reason("c4_state_unavailable", "--port", "18767")
    age_ns = json.loads(raw)["expires_monotonic_ns"] - time.monotonic_ns()
    if age_ns > 0:
        time.sleep(age_ns / 1e9 + 0.2)
    check_reason("monitoring_stale", "--snapshot", stale)
    assert REF["endpoint_network"](report()["namespace_pids"]) == endpoints
    record("duplicate_polling", healthy_records=1, managed_attempt_count=0)
    os.kill(report()["worker_pid"], signal.SIGTERM)
    for _ in range(60):
        if report()["status"] == "failed":
            break
        time.sleep(0.2)
    assert report()["status"] == "failed"
    check_reason("monitoring_unavailable")
    assert read_state() == previous and counters() == after_noop
    record("zero_managed_writes", before=start_count, after=counters(), managed_fingerprints=previous)
    OUTPUT.write_text(json.dumps(dict(generation=initial["lab_generation"], state=previous, endpoints=endpoints)))
    # Retain a private copy for the obsolete-generation check after the lab restarts.
    save_snapshot("obsolete.json", raw)
else:
    old = json.loads(OUTPUT.read_text())
    first = healthy()
    check_reason("generation_mismatch", "--snapshot", str(FILES / "obsolete.json"))
    assert first["lab_generation"] != old["generation"] and read_state() == old["state"]
    assert REF["endpoint_network"](report()["namespace_pids"]) == old["endpoints"]
    current = counters()
    assert current["managed_writes"] > 0 and current["protected_operations"] == 0
    audit = [json.loads(line) for line in (PRIVATE / "audit.jsonl").read_text().splitlines()]
    assert not any(item.get("route") == "/recovery/operations" for item in audit)
    record("rollover", counters=current, previous_generation=old["generation"], current_generation=first["lab_generation"])
