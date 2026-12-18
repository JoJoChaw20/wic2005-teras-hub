"""Readback, validation, authorization, and policy assertions for the Phase 5 lab."""

import http.client
import json
from pathlib import Path
import runpy
import shutil
import stat
import subprocess
import sys
import uuid

from automation.validate import fingerprint
from monitoring.live_history import load_snapshot, validate_history
import yaml


PRIVATE = Path("/tmp/teras-phase2a")
OUT = Path("/tmp/teras-phase5")
TOKENS = {role: (PRIVATE / role).read_text("ascii") for role in ("operator", "recovery")}
READER = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
          "--no-new-privs", "--bounding-set=-all"]


def emit(check, **data):
    result = json.dumps(dict(check=check, **data))
    assert all(token not in result for token in TOKENS.values())
    print(result, flush=True)


def call(method, address, expected, *, role="operator", data=None):
    conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=20)
    headers = {"Content-Type": "application/json"}
    if role is not None:
        headers["Authorization"] = "Bearer " + TOKENS[role]
    try:
        conn.request(method, address, None if data is None else json.dumps(data), headers)
        response = conn.getresponse()
        raw = response.read()
        assert all(token.encode() not in raw for token in TOKENS.values())
        body = json.loads(raw)
        assert response.status == expected, (address, response.status, body.get("error"))
        return body
    finally:
        conn.close()


def count():
    return len((PRIVATE / "managed-write-attempts").read_bytes().splitlines())


def ns(pid, command):
    return subprocess.check_output(["nsenter", f"--net=/proc/{pid}/ns/net", "--", *command],
                                   timeout=8, text=True)


def main():
    assert len(set(TOKENS.values())) == 2
    for role in TOKENS:
        info = (PRIVATE / role).stat()
        assert (info.st_uid, stat.S_IMODE(info.st_mode), info.st_nlink) == (0, 0o600, 1)
    before = count()
    assert before > 0
    # Reuse the established role, origin, ownership, no-op and used-plan checks.
    assert runpy.run_path("/lab/tests/phase2a_live_acceptance.py")["check"]() == 0
    operator = call("GET", "/state", 200)
    recovery = call("GET", "/recovery/state", 200, role="recovery")
    expected = fingerprint(yaml.safe_load(Path("/lab/intent/teras-hub.yaml").read_text()))
    assert operator["intent_fingerprint"] == recovery["intent_fingerprint"] == expected
    assert operator["observed_fingerprint"] == recovery["observed_fingerprint"]
    for intent, code in (("invalid-example", 422), ("phase5-invalid", 422), ("unapproved", 400)):
        call("POST", "/plan", code, data={"intent": intent})
    plan = call("POST", "/plan", 200, data={"intent": "phase5-stale"})
    assert not plan["changes"]
    shutil.copyfile("/lab/intent/examples/bad-tenant-in-management.yaml", OUT / "stale.yaml")
    refused = call("POST", "/apply", 409, data={"plan_id": plan["id"]})
    assert refused["error"] == "stale_intent"
    assert count() == before
    emit("intents_and_plans", fingerprint=expected, invalid_fixtures=2, unknown_intents=1,
         stale_reason=refused["error"], before=before, after=count())

    assert recovery["scope"] == "in_sync"
    assert recovery["admission_enabled"] is False and recovery["admission_reason"] == "recovery_disabled"
    payload = {key: recovery[key] for key in ("lab_generation", "ticket", "intent_fingerprint", "observed_fingerprint")}
    payload.update(operation="restore_ipv4_forward_rule_10", operation_id=uuid.uuid4().hex, budget_ms="15000")
    call("POST", "/recovery/operations", 403, data=payload)
    call("POST", "/recovery/operations", 400, role="recovery", data=dict(payload, operation="unsupported"))
    result = call("POST", "/recovery/operations", 409, role="recovery", data=payload)
    assert (result["status"], result["reason"], result["writes"]) == ("rejected", "recovery_disabled", 0)
    assert result == call("GET", "/recovery/operations/" + payload["operation_id"], 200, role="recovery")
    assert count() == before
    emit("protected_recovery", status=result["status"], reason=result["reason"], managed_writes=count()-before)

    marker = load_snapshot(Path("/monitor/session.json"), shared_gid=65534)
    report = load_snapshot(Path("/monitor/status.json"), shared_gid=65534)
    history = validate_history(report, **marker)
    for row in history.observations:
        port = row["port"]
        assert row["outcome"] == ("timeout" if port == 8081 else "success")
        if port == 8081:
            assert row["connected"] is False
        elif port == 8080:
            assert row["identity"] == "a2"
    emit("native_phase1_history", valid=True, sequence=history.last_sequence,
         observations=[dict(row) for row in history.observations])

    fabric = json.loads((OUT / "fabric.json").read_text())
    for node, pid in fabric["endpoint_pids"].items():
        assert ns(pid, [sys.executable, "-c", """
import socket
try:
    socket.create_connection(("127.0.0.1", 8767), timeout=1)
except ConnectionRefusedError:
    print("refused")
"""]).strip() == "refused"
    for node in ("a1", "a2", "b1", "sensor"):
        measured = json.loads(ns(fabric["endpoint_pids"][node],
                                 [sys.executable, "-B", "-m", "monitoring.recovery_controls", node, "after"]))
        assert measured and all(value is True for value in measured.values()), measured
        emit("tenant_traffic_controls", node=node, controls=measured)
    subprocess.run(READER + ["sh", "-ec",
                   "test ! -r /tmp/teras-phase2a/operator && test ! -w /monitor/status.json"], check=True)
    output = subprocess.check_output(READER + [sys.executable, "-B", "-m", "recovery.live_observer",
                                     "--observation-only", "--token-file", "/tmp/teras-phase3-reader/recovery",
                                     "--polls", "8"], text=True, timeout=36)
    observations = [json.loads(line) for line in output.splitlines()]
    assert any(item["reason"] == "healthy" for item in observations)
    assert all(item["mutation_submitted"] is False and item["operation_executed"] is False for item in observations)
    assert count() == before and call("GET", "/state", 200)["observed_fingerprint"] == operator["observed_fingerprint"]
    assert all(token not in (PRIVATE / "audit.jsonl").read_text() for token in TOKENS.values())
    emit("isolation_and_observer", tenant_loopback_refusals=len(fabric["endpoint_pids"]),
         observer=observations, protected_credential_distinct=True, credential_mode="0600",
         fingerprint=operator["observed_fingerprint"], startup_counter=before, final_counter=count())


if __name__ == "__main__":
    main()
