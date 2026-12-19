"""Read-only protected recovery and zero-write measurements in the dedicated lab."""
import hashlib
import http.client
import json
from pathlib import Path
import runpy
import sys
import uuid

from automation.c4.protected_recovery import OPERATION

PRIVATE = Path("/tmp/teras-phase2a")
SAVED = Path("/tmp/phase2bc-rejected.json")
REF = runpy.run_path("/lab/evidence/c5/phase1a-live-run-02/check.py")
TOKENS = {actor: (PRIVATE / actor).read_text("ascii") for actor in ("operator", "recovery")}


def call(method, path, actor="recovery", data=None):
    conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=45)
    try:
        headers = {"Content-Type": "application/json"}
        if actor:
            headers["Authorization"] = "Bearer " + TOKENS[actor]
        conn.request(method, path, json.dumps(data) if data is not None else None, headers)
        response = conn.getresponse()
        raw = response.read()
        assert all(token.encode() not in raw for token in TOKENS.values())
        return response.status, json.loads(raw)
    finally:
        conn.close()


def expected(label, code, method, path, **kwargs):
    got, body = call(method, path, **kwargs)
    print(json.dumps({"check": label, "http": got, "status": body.get("status"),
                      "reason": body.get("reason", body.get("error"))}), flush=True)
    assert got == code, (label, got)
    return body


def state():
    report = json.loads(Path("/monitor/status.json").read_text())
    REF["validate_snapshot"](report)
    operator = expected("operator full state", 200, "GET", "/state", actor="operator")
    assert operator["in_sync"] and operator["managed"]
    recovery = expected("coherent protected state", 200, "GET", "/recovery/state")
    for key in ("intent_fingerprint", "observed_fingerprint"):
        assert recovery[key] == operator[key]
    assert recovery["admission_enabled"] is False and recovery["admission_reason"] == "recovery_disabled"
    assert recovery["scope"] == "in_sync"
    assert recovery["lab_generation"] == report["lab_generation"]
    assert recovery["monitoring"]["status"] == "fresh" and recovery["monitoring"]["revision_attested"] is False
    for name in ("status.json", "session.json"):
        mode = (Path("/monitor") / name).stat()
        assert (mode.st_uid, mode.st_gid, mode.st_mode & 0o777) == (0, 65534, 0o640)
    assert {file.name for file in Path("/monitor").iterdir() if not file.name.startswith(".status-")} == {
        "status.json", "session.json", ".writer"}
    return recovery, REF["endpoint_network"](report["namespace_pids"])


def measurement():
    return {"attempts": len((PRIVATE / "managed-write-attempts").read_bytes().splitlines()),
            "operations": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                           for path in sorted((PRIVATE / "store/operations").glob("*.json"))},
            "plans": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in sorted((PRIVATE / "store/plans").glob("*.json"))}}


def public_state(state):
    return {key: value for key, value in state.items() if key != "ticket"}


def first():
    before = measurement()
    assert before["attempts"] > 0
    recovery, endpoints = state()
    data = {key: recovery[key] for key in ("lab_generation", "intent_fingerprint", "observed_fingerprint", "ticket")}
    data.update(operation=OPERATION, operation_id=uuid.uuid4().hex, budget_ms="20000")
    lookup = "/recovery/operations/" + data["operation_id"]
    missing = "/recovery/operations/" + uuid.uuid4().hex
    expected("no credential", 401, "GET", "/recovery/state", actor=None)
    expected("operator denied protected route", 403, "POST", "/recovery/operations", actor="operator", data=data)
    expected("recovery denied general plan", 403, "POST", "/plan", data={"intent": "baseline"})
    expected("recovery denied general apply", 403, "POST", "/apply", data={"plan_id": "plan-000000000000"})
    expected("out of scope operation", 400, "POST", "/recovery/operations", data=dict(data, operation="unapproved"))
    expected("oversized malformed object", 400, "POST", "/recovery/operations", data={"intent": "x"*4096})
    expected("origin spoof", 400, "POST", "/recovery/operations", data=dict(data, origin="operator"))
    expected("unknown correlation", 404, "GET", missing)
    record = expected("disabled mode refuses", 409, "POST", "/recovery/operations", data=data)
    assert (record["status"], record["reason"], record["writes"]) == ("rejected", "recovery_disabled", 0)
    assert expected("duplicate same refusal", 409, "POST", "/recovery/operations", data=data) == record
    expected("conflicting correlation", 409, "POST", "/recovery/operations", data=dict(data, budget_ms="19000"))
    assert expected("authorized status", 200, "GET", lookup) == record
    expected("operator denied recovery history", 403, "GET", lookup, actor="operator")
    final, routes = state()
    assert before == measurement() and endpoints == routes
    assert all(recovery[key] == final[key] for key in ("intent_fingerprint", "observed_fingerprint", "lab_generation"))
    assert all(token not in (PRIVATE / "audit.jsonl").read_text("utf-8") for token in TOKENS.values())
    result = {"record": record, "state": public_state(recovery), "endpoints": endpoints,
              "before": before, "after": measurement(), "rejected_mutation_attempts": 0}
    SAVED.write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps({"result": result}, indent=2))


def restarted():
    old = json.loads(SAVED.read_text())
    baseline = measurement()
    current, endpoints = state()
    assert endpoints == old["endpoints"]
    for key in ("intent_fingerprint", "observed_fingerprint"):
        assert current[key] == old["state"][key]
    assert current["lab_generation"] != old["state"]["lab_generation"]
    assert baseline["attempts"] > 0 and len(baseline["operations"]) == len(old["after"]["operations"]) + 1
    assert all(baseline["operations"][name] == digest for name, digest in old["after"]["operations"].items())
    lookup = "/recovery/operations/" + old["record"]["operation_id"]
    assert expected("durable refusal after restart", 200, "GET", lookup) == old["record"]
    expected("cross-role durable record", 403, "GET", lookup, actor="operator")
    assert measurement() == baseline
    print(json.dumps({"restart_startup": baseline, "verified_against_first_generation": public_state(current),
                      "rejected_mutation_attempts": 0}, indent=2))


if sys.argv[1] == "first":
    first()
else:
    restarted()
