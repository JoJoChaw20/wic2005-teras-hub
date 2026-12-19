"""Maintained guarded-recovery acceptance; preserve the archived Phase 4 run."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import runpy
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "evidence/c5-c6/phase4-run-01"
LAB = Path("/tmp/teras-phase4-lab")
CLIENT = Path("/tmp/teras-phase4-scheduler")
READBACK_BUDGET = 15
READBACK_RETRY_DELAY = 0.2


PRIVATE = Path("/tmp/teras-phase2a")
SNAPSHOT = Path("/monitor/status.json")
OUTPUT = LAB / "scheduler.jsonl"
ROOT_PREFIX = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
               "--no-new-privs", "--bounding-set=-all"]
COMMAND = ROOT_PREFIX + ["python3", "-B", "-m", "recovery.guarded", "--enable-guarded-recovery",
                         "--token-file", "/tmp/teras-phase3-reader/recovery",
                         "--state-directory", str(CLIENT)]


def emit(check, **data):
    print(json.dumps(dict(check=check, **data)), flush=True)


def events():
    return [json.loads(line) for line in OUTPUT.read_text().splitlines() if line.endswith("}")]


def expect(predicate, timeout=95):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        for row in events():
            if predicate(row):
                return row
        if proc.poll() is not None:
            raise RuntimeError("guarded scheduler stopped")
        time.sleep(0.3)
    raise TimeoutError("expected guarded event missing")


def state():
    return json.loads(SNAPSHOT.read_text())


def key_state(value):
    return {field: value[field] for field in ("lab_generation", "scope",
                                             "intent_fingerprint", "observed_fingerprint", "admission_enabled",
                                             "admission_reason", "observation_safety", "monitoring")}


def writes():
    return len((PRIVATE / "managed-write-attempts").read_bytes().splitlines())


def ledger():
    path = PRIVATE / "store/protected-recovery/operations.sqlite"
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        return [json.loads(row[0]) for row in db.execute("SELECT record FROM operations")]


def request(path, token, body=None):
    """Retry only contended readback GETs, never mutations or other failures."""
    method = "GET" if body is None else "POST"
    deadline = time.monotonic() + READBACK_BUDGET
    attempts = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"C4 readback {path} remained writer_busy after {attempts} attempts")
        attempts += 1
        conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=min(6, remaining))
        try:
            conn.request(method, path, json.dumps(body) if body is not None else None,
                         {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            response = conn.getresponse()
            status, value = response.status, json.loads(response.read())
        finally:
            conn.close()
        if not (method == "GET" and path in ("/state", "/recovery/state")
                and status == 409 and type(value) is dict and value.get("error") == "writer_busy"):
            return status, value
        emit("readback_retry", path=path, attempt=attempts, status=status, reason="writer_busy")
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(READBACK_RETRY_DELAY, remaining))


def fingerprints():
    token = (PRIVATE / "operator").read_text("ascii")
    status, value = request("/state", token)
    assert status == 200
    digests = {key: hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
               for key, item in value["managed"].items()}
    return dict(fingerprints={field: value[field] for field in ("intent_fingerprint", "observed_fingerprint")},
                resource_digests=digests)


def main():
    global proc
    # Reuse the fixed lab and fault fixtures without changing historical evidence.
    bootstrap = runpy.run_path(str(FIXTURES / "bootstrap.py"))
    assert bootstrap["LAB"] == LAB and bootstrap["CLIENT"] == CLIENT
    mode = bootstrap["mode"]
    fault_helper = runpy.run_path(str(FIXTURES / "fault_rule10.py"))
    inject, readback = fault_helper["inject"], fault_helper["readback"]
    subprocess.run(ROOT_PREFIX + ["sh", "-ec", "test ! -r /tmp/teras-phase2a/operator && test ! -w /monitor/status.json"],
                   check=True)
    assert writes() > 0 and not ledger()
    start = writes()
    assert request("/recovery/state", "x" * 43)[0] == 401
    before = readback()
    assert before["scope"] == "in_sync" and before["admission_enabled"] is False
    resource_baseline = fingerprints()
    operator = (PRIVATE / "operator").read_text("ascii")
    status, plan = request("/plan", operator, {"intent": "baseline"})
    assert status == 200 and plan["changes"] == []
    status, op = request("/apply", operator, {"plan_id": plan["id"]})
    assert status == 200 and op["write_count"] == 0
    for node in ("a1", "a2", "b1"):
        namespace = state()["namespace_pids"][node]
        data = subprocess.check_output(["nsenter", f"--net=/proc/{namespace}/ns/net", "--", sys.executable,
                                       "-B", "-m", "monitoring.recovery_controls", node, "after"],
                                      timeout=6, text=True)
        checks = json.loads(data)
        assert all(checks.values()), checks
        emit("baseline_namespace_controls", node=node, checks=checks)
    emit("baseline", state=key_state(before), resources=resource_baseline, managed_write_attempts=start)
    with OUTPUT.open("w") as out:
        proc = subprocess.Popen(COMMAND, stdout=out, stderr=subprocess.STDOUT)
        try:
            emit("disabled", decision=expect(lambda row: row.get("reason") == "recovery_disabled", 12))
            mode(enabled=True, manual_change=True)
            emit("manual_change_refused", decision=expect(lambda row: row.get("reason") == "manual_change", 12))
            mode(enabled=True)
            emit("healthy_enabled", decision=expect(lambda row: row.get("reason") == "healthy", 30))
            assert writes() == start and not ledger()
            fault = inject()
            emit("authorized_fault", **fault)
            faulted = readback()
            assert faulted["scope"] == "exact_missing_rule_10"
            resource_fault = fingerprints()
            delta = [field for field in resource_baseline["resource_digests"]
                     if resource_baseline["resource_digests"][field] != resource_fault["resource_digests"][field]]
            assert len(delta) == 1 and delta[0].endswith("/br-policy"), delta
            emit("faulted_readback", state=key_state(faulted), changed_resources=delta)
            verified = expect(lambda row: row.get("event") == "protected_operation", 90)
            assert verified["status"] == "verified", verified
            assert verified["writes"] == 1 and verified["verification"]["post_operation_controls"]["stage"] == "after"
            assert verified["verification"]["post_operation_controls"]["started_monotonic_ns"] > verified[
                "pre_operation_controls"]["completed_monotonic_ns"]
            assert writes() == start + 1
            operations = ledger()
            assert len(operations) == 1 and operations[0]["status"] == "verified"
            assert fingerprints() == resource_baseline
            evidence_rows = [row for row in state()["history"]["entries"] if
                             row["probe"] == "a1-a2-v4-tcp-8080"
                             and row["started_unix_ns"] >= fault["started_unix_ns"]]
            emit("verified_restoration", record=operations[0], managed_write_attempts=writes(),
                 actual_fault_observations=evidence_rows,
                 fault_to_verified_ms=(verified["completed_at_unix_ns"] - fault["started_unix_ns"]) / 1e6)
            os.kill(state()["worker_pid"], signal.SIGTERM)
            emit("monitoring_worker_refused", decision=expect(lambda row: row.get("reason") ==
                 "monitoring_unavailable" or row.get("reason") == "cooldown", 20))
            for _ in range(40):
                if state()["status"] == "failed":
                    break
                time.sleep(0.2)
            assert state()["status"] == "failed"
            emit("owned_worker_exit", status=state()["status"], reason=state()["reason"],
                 protected_monitoring=readback()["monitoring"]["status"])
            assert writes() == start + 1 and ledger() == operations
        finally:
            mode()
            proc.terminate()
            try:
                proc.wait(timeout=23)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
            emit("automatic_mode_disabled", operations=ledger(), managed_write_attempts=writes())
            for row in events():
                emit("scheduler_event", event=row)


if __name__ == "__main__":
    main()
