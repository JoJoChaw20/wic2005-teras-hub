"""Record the additional live checks with only synthetic credentials and no-op applies."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
from pathlib import Path
import runpy
import secrets
import stat
import subprocess
import sys
import threading
import time

from monitoring.live_history import load_snapshot, validate_history

PRIVATE = Path("/tmp/teras-phase2a")
HERE = Path(__file__).parent
REF = runpy.run_path("/lab/evidence/c5/phase1a-live-run-02/check.py")
TOKENS = {role: (PRIVATE / role).read_text("ascii") for role in ("operator", "recovery")
          if (PRIVATE / role).is_file()}
SUMMARY = {"intent_fingerprint", "observed_fingerprint", "in_sync"}
OUTPUT_LOCK = threading.Lock()


def report(label, result):
    serialized = json.dumps({"check": label, "result": result})
    assert all(value not in serialized for value in TOKENS.values())
    with OUTPUT_LOCK:
        print(serialized, flush=True)


def request(method, path, actor="operator", data=None, raw=None, headers=None):
    if data is not None:
        raw = json.dumps(data).encode("ascii")
    if headers is None:
        headers = [("Authorization", "Bearer " + TOKENS[actor])] if actor else []
    if raw is not None:
        headers = [*headers, ("Content-Type", "application/json"), ("Content-Length", str(len(raw)))]
    conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=45)
    try:
        conn.putrequest(method, path)
        for name, value in headers:
            conn.putheader(name, value)
        conn.endheaders(raw)
        response = conn.getresponse()
        payload = response.read().decode("utf-8")
        assert all(value not in payload for value in TOKENS.values())
        return response.status, json.loads(payload) if payload else {}
    finally:
        conn.close()


def check(label, expected, method, path, **kwargs):
    status, response = request(method, path, **kwargs)
    values = response if status != 200 else {"fields": sorted(response)}
    if status == 200 and set(response) == SUMMARY:
        values = response
    report(label, {"status": status, "expected": expected, "response": values})
    assert status == expected, label
    return response


def writes():
    return len((PRIVATE / "managed-write-attempts").read_bytes().splitlines())


def records(kind):
    return sorted((PRIVATE / "store" / kind).glob("*.json"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot():
    marker_path = Path("/monitor/session.json")
    snapshot_path = Path("/monitor/status.json")
    for _ in range(15):
        marker = load_snapshot(marker_path, shared_gid=65534)
        row = load_snapshot(snapshot_path, shared_gid=65534)
        if marker == load_snapshot(marker_path, shared_gid=65534):
            history = validate_history(row, **marker)
            return row, history
        time.sleep(.1)
    raise AssertionError("No coherent publication")


def state():
    row, history = snapshot()
    response = request("GET", "/state")[1]
    assert response["in_sync"] and row["schema_version"] == 2
    REF["validate_snapshot"](row)
    for path, mode in ((Path("/monitor"), 0o750), (Path("/monitor/session.json"), 0o640),
                       (Path("/monitor/status.json"), 0o640)):
        info = path.stat()
        assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 65534, mode)
    assert {p.name for p in Path("/monitor").iterdir() if not p.name.startswith(".status-")} == {
        ".writer", "session.json", "status.json"}
    processes = [row["worker_pid"], *row["listener_pids"]]
    report("managed_state", {**{key: response[key] for key in SUMMARY},
           "operations": [path.name for path in records("operations")],
           "operation_sha256": {path.name: digest(path) for path in records("operations")},
           "driver_attempts": writes(), "endpoints": REF["endpoint_network"](row["namespace_pids"]),
           "generation": {key: row[key] for key in ("lab_generation", "worker_generation")},
           "observations": row["observations"], "last_sequence": history.last_sequence,
           "namespace_pids": row["namespace_pids"], "pids": processes,
           "monitor_namespaces": [os.readlink(f"/proc/{pid}/ns/net") for pid in processes]})
    assert os.readlink(f"/proc/{row['worker_pid']}/ns/net") == os.readlink(f"/proc/{row['namespace_pids']['a1']}/ns/net")
    assert len(row["listener_pids"]) == 8
    for role in TOKENS:
        info = (PRIVATE / role).stat()
        assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), info.st_nlink) == (0, 0, 0o600, 1)
        report("credential_permissions", {"role": role, "uid": info.st_uid, "gid": info.st_gid,
                                           "mode": "0600", "links": info.st_nlink})


def extended():
    original = request("GET", "/state")[1]
    limited = check("recovery summary", 200, "GET", "/state", actor="recovery")
    assert set(limited) == SUMMARY and "managed" in original
    assert limited == {key: original[key] for key in SUMMARY}
    before_count = writes()
    before_ops = {path.name: digest(path) for path in records("operations")}
    confirmed = sum(json.loads(path.read_text())["write_count"] for path in records("operations"))
    assert confirmed == before_count > 0
    plan = check("plan creation", 200, "POST", "/plan", data={"intent": "baseline"})
    plan_id = plan["id"]
    assert plan["principal"] == "operator" and not plan["changes"]
    path = f"/plans/{plan_id}"
    saved = PRIVATE / "store/plans" / f"{plan_id}.json"
    prior_plan = digest(saved)
    check("operator plan retrieval", 200, "GET", path)
    for actor in ("operator", "recovery"):
        valid = ("Authorization", "Bearer " + TOKENS[actor])
        for case, headers in (
            ("duplicate", [valid, valid]),
            ("conflicting", [valid, ("Authorization", "Bearer " + TOKENS["recovery" if actor == "operator" else "operator"])]),
            ("malformed", [("Authorization", "Bearer  " + TOKENS[actor])]),
        ):
            check(f"{actor} {case} authorization", 401, "GET", "/state", headers=headers)
    check("missing authorization", 401, "GET", "/state", actor=None)
    check("invalid token", 401, "GET", "/state", headers=[("Authorization", "Bearer " + secrets.token_urlsafe(32))])
    for actor, expected in (("operator", 400), ("recovery", 403)):
        for label, payload in (("invalid JSON", b'{'), ("duplicate field", b'{"intent":"baseline","intent":"baseline"}'),
                               ("oversized", b' ' * 4097)):
            check(f"{actor} {label}", expected, "POST", "/plan", actor=actor, raw=payload)
    for label, expected, method, route, actor, data in (
        ("unsupported route", 404, "GET", "/phase2a-unknown", "operator", None),
        ("unsupported method", 405, "DELETE", "/plan", "operator", None),
        ("invalid record ID", 404, "GET", "/operations/invalid", "operator", None),
        ("invalid apply ID", 400, "POST", "/apply", "operator", {"plan_id": "invalid"}),
        ("unsupported field", 404, "POST", "/plan", "operator", {"intent": "baseline", "extra": "none"}),
        ("role spoof", 404, "POST", "/plan", "operator", {"intent": "baseline", "role": "c5"}),
        ("origin spoof", 403, "POST", "/apply", "operator", {"plan_id": plan_id, "origin": "c5"}),
        ("recovery plan", 403, "POST", "/plan", "recovery", {"intent": "baseline"}),
        ("recovery apply", 403, "POST", "/apply", "recovery", {"plan_id": plan_id, "origin": "operator"}),
        ("recovery protected plan", 403, "GET", path, "recovery", None),
        ("recovery protected operation", 403, "GET", "/operations/" + next(iter(before_ops)).removesuffix(".json"), "recovery", None),
    ):
        check(label, expected, method, route, actor=actor, data=data)

    def concurrent(index):
        role = "operator" if index % 2 else "recovery"
        return check(f"parallel {index} {role}", 200 if role == "operator" else 403,
                     "GET" if role == "operator" else "POST", path if role == "operator" else "/apply",
                     actor=role, data=None if role == "operator" else {"plan_id": plan_id})

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(concurrent, range(12)))

    assert writes() == before_count and {p.name: digest(p) for p in records("operations")} == before_ops
    assert digest(saved) == prior_plan and json.loads(saved.read_bytes())["status"] == "planned"
    assert request("GET", "/state", "recovery") == (200, limited)
    report("rejected batch unchanged", {"attempts_before": before_count, "attempts_after": writes(),
          "confirmed_managed_writes_before": confirmed, "confirmed_managed_writes_after": confirmed,
          "plan_id": plan_id, "principal": "operator", "plan_sha256_before": prior_plan,
          "plan_sha256_after": digest(saved), "operations": before_ops, "fingerprints": limited})

    # Change the descriptive metadata of an isolated draft. Its original plan is empty.
    draft = PRIVATE / "catalog-baseline.yaml"
    stale = check("draft no-op plan", 200, "POST", "/plan", data={"intent": "acceptance-copy"})
    assert not stale["changes"]
    content = draft.read_bytes()
    before = b"description: a1-to-a2-service}"
    assert before in content
    draft.write_bytes(content.replace(before, b"description: a1-to-a2-service-phase2a}", 1))
    try:
        error = check("stale intent", 409, "POST", "/apply", data={"plan_id": stale["id"]})
        assert error == {"error": "stale_intent"}
    finally:
        draft.write_bytes(content)
    assert writes() == before_count and {p.name: digest(p) for p in records("operations")} == before_ops

    operation = check("legacy operator origin no-op", 200, "POST", "/apply",
                      data={"plan_id": plan_id, "origin": "operator"})
    assert operation["origin"] == operation["principal"] == "operator"
    assert operation["write_count"] == 0 and operation["status"] == "succeeded"
    check("operator operation retrieval", 200, "GET", f"/operations/{operation['id']}")
    assert check("used plan", 409, "POST", "/apply", data={"plan_id": plan_id}) == {"error": "plan_already_used"}
    old = check("plan retained for restart", 200, "POST", "/plan", data={"intent": "baseline"})
    assert not old["changes"]
    (Path("/tmp/phase2a-expire-id")).write_text(old["id"], encoding="ascii")
    assert writes() == before_count and len(records("operations")) == len(before_ops) + 1
    assert request("GET", "/state", "recovery") == (200, limited)
    report("end of first generation", {"writes": writes(), "extra_operation": operation["id"],
                                       "extra_write_count": operation["write_count"], "unused_plan": old["id"]})


def restarted():
    assert set(TOKENS) == {"operator"}
    status, state_data = request("GET", "/state")
    assert status == 200 and state_data["in_sync"] and "managed" in state_data
    check("recovery not enrolled", 401, "GET", "/state",
          headers=[("Authorization", "Bearer " + secrets.token_urlsafe(32))])
    plan_id = Path("/tmp/phase2a-expire-id").read_text("ascii")
    before = writes(), [p.name for p in records("operations")]
    record = check("old operator plan readable", 200, "GET", "/plans/" + plan_id)
    assert record["status"] == "expired"
    assert check("expired operator plan", 409, "POST", "/apply", data={"plan_id": plan_id}) == {"error": "plan_expired"}
    assert before == (writes(), [p.name for p in records("operations")])
    report("operator-only startup", {"only_operator_file": True, "expired_plan": plan_id, "attempts": writes()})
    state()


def audit():
    lines = (PRIVATE / "audit.jsonl").read_text("utf-8")
    assert all(token not in lines for token in TOKENS.values())
    rows = [json.loads(line) for line in lines.splitlines()]
    for row in rows:
        if row["event"] == "c4_authentication_failed":
            assert row["principal"] is None
        if row["event"] == "c4_request_admitted" and row["principal"] == "c5":
            assert row["route"] == "/state"
    counts = {}
    for row in rows:
        key = f"{row['event']} / {row.get('principal')}"
        counts[key] = counts.get(key, 0) + 1
    if "recovery" in TOKENS:
        assert counts["c4_request_admitted / c5"] and counts["c4_authorization_failed / c5"]
        assert counts["c4_authorization_failed / operator"] and counts["c4_apply_succeeded / operator"]
    assert counts["c4_authentication_failed / None"]
    report("audit validation", counts)


def isolate():
    row, _ = snapshot()
    loopback_check = (
        "import socket, sys\n"
        "try:\n"
        "    with socket.create_connection(('127.0.0.1', 8767), timeout=2):\n"
        "        sys.exit(1)\n"
        "except ConnectionRefusedError:\n"
        "    print('connection refused in tenant loopback namespace')\n"
    )
    management = os.readlink("/proc/self/ns/net")
    for name, pid in row["namespace_pids"].items():
        namespace = os.readlink(f"/proc/{pid}/ns/net")
        assert namespace != management
        result = subprocess.check_output(["mnexec", "-a", str(pid), "python3", "-B", "-c", loopback_check],
                                         text=True, timeout=5).strip()
        report("tenant management isolation", {"endpoint": name, "namespace": namespace,
              "management_namespace": management, "localhost_8767": result})


globals()[sys.argv[1]]()
