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

from monitoring.live_history import load_snapshot
from monitoring.research_history import service_state, validate_report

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
    current = state()
    try:
        research = load_snapshot(Path("/monitor/research-status.json"), shared_gid=65534)
    except (OSError, ValueError) as error:
        research = {"diagnostic_error": type(error).__name__}
    raise TimeoutError(json.dumps({
        "message": "expected guarded event missing",
        "recent_decisions": events()[-5:],
        "c4_research": current.get("monitoring", {}).get("research"),
        "research_report": research,
    }))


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


def protected_readback():
    token = (PRIVATE / "recovery").read_text(encoding="ascii")
    status, value = request("/recovery/state", token)
    if status != 200:
        raise RuntimeError(f"protected C4 readback unavailable: HTTP {status}, {value}")
    value.pop("ticket", None)
    return value


def fingerprints():
    token = (PRIVATE / "operator").read_text("ascii")
    status, value = request("/state", token)
    assert status == 200
    digests = {key: hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
               for key, item in value["managed"].items()}
    return dict(fingerprints={field: value[field] for field in ("intent_fingerprint", "observed_fingerprint")},
                resource_digests=digests)


def research_state():
    session = load_snapshot(Path("/monitor/research-session.json"), shared_gid=65534, max_bytes=512)
    report = load_snapshot(Path("/monitor/research-status.json"), shared_gid=65534)
    _, rows = validate_report(report, **session)
    return report, service_state(rows)


def wait_research_health(expected, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        report, health = research_state()
        if report["status"] == "running" and health == expected:
            return report
        time.sleep(0.25)
    raise TimeoutError(f"research observation state did not become {expected}")


def research_firewall(enabled):
    pid = state()["namespace_pids"]["b2"]
    namespace = f"/proc/{pid}/ns/net"
    prefix = ["nsenter", f"--net={namespace}", "--", "nft"]
    if enabled:
        subprocess.run(prefix + ["add", "table", "inet", "teras_curveball"], check=True, timeout=3)
        subprocess.run(prefix + ["add", "chain", "inet", "teras_curveball", "input",
                                 "{ type filter hook input priority -100; policy accept; }"],
                       check=True, timeout=3)
        subprocess.run(prefix + ["add", "rule", "inet", "teras_curveball", "input",
                                 "tcp", "dport", "8080", "drop"], check=True, timeout=3)
        return subprocess.check_output(prefix + ["list", "table", "inet", "teras_curveball"],
                                       text=True, timeout=3)
    subprocess.run(prefix + ["delete", "table", "inet", "teras_curveball"], check=True, timeout=3)
    return ""


def main():
    global proc
    # Reuse the fixed lab and fault fixtures without changing historical evidence.
    bootstrap = runpy.run_path(str(FIXTURES / "bootstrap.py"))
    assert bootstrap["LAB"] == LAB and bootstrap["CLIENT"] == CLIENT
    mode = bootstrap["mode"]
    fault_helper = runpy.run_path(str(FIXTURES / "fault_rule10.py"))
    inject, readback = fault_helper["inject"], protected_readback
    subprocess.run(ROOT_PREFIX + ["sh", "-ec", "test ! -r /tmp/teras-phase2a/operator && test ! -w /monitor/status.json"],
                   check=True)
    assert writes() > 0 and not ledger()
    start = writes()
    assert request("/recovery/state", "x" * 43)[0] == 401
    before = protected_readback()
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
            faulted = expect(lambda row: row.get("scope") == "exact_missing_rule_10", 30)
            assert faulted["observed_fingerprint"] != before["observed_fingerprint"]
            emit("faulted_observation", decision=faulted)
            research_fault = research_firewall(True)
            try:
                emit("combined_research_fault", nft_table=research_fault)
                down_report = wait_research_health("down")
                decision = expect(lambda row: row.get("reason") == "research_service_not_healthy"
                                  and row.get("scope") == "exact_missing_rule_10", 30)
                assert writes() == start and not ledger()
                emit("repair_refused_without_research_health", decision=decision,
                     observed_report=down_report,
                     managed_write_attempts=writes(), protected_operations=ledger())
            finally:
                research_firewall(False)
            up_report = wait_research_health("up")
            emit("research_service_restored", report=up_report)
            verified = expect(lambda row: row.get("event") == "protected_operation", 90)
            assert verified["status"] == "verified", verified
            assert verified["writes"] == 1 and verified["verification"]["post_operation_controls"]["stage"] == "after"
            assert verified["verification"]["post_operation_controls"]["started_monotonic_ns"] > verified[
                "pre_operation_controls"]["completed_monotonic_ns"]
            assert writes() == start + 1
            operations = ledger()
            assert len(operations) == 1 and operations[0]["status"] == "verified"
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
            mode()
            proc.terminate()
            proc.wait(timeout=5)
            final_readback = protected_readback()
            assert final_readback["monitoring"]["status"] == "unavailable"
            assert fingerprints() == resource_baseline
            emit("owned_worker_exit", status=state()["status"], reason=state()["reason"],
                 protected_monitoring=final_readback["monitoring"]["status"])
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
