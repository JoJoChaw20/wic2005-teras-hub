"""Test harness for a later, separately authorized Phase 2A lab run."""

import http.client
import json
import os
import secrets
import stat
import sys
from pathlib import Path

PRIVATE = Path("/tmp/teras-phase2a")
WRITE_ATTEMPTS = PRIVATE / "managed-write-attempts"
STATE_FIELDS = {"intent_fingerprint", "observed_fingerprint", "in_sync"}


def start():
    from automation.c4 import __main__ as c4
    from automation.c4.driver import LabDriver
    from security.service import TOKEN_ENV

    PRIVATE.mkdir(mode=0o700, exist_ok=False)
    inherited = os.umask(0o077)
    try:
        for role in ("operator", "recovery"):
            with (PRIVATE / role).open("x", encoding="ascii") as stream:
                stream.write(secrets.token_urlsafe(32))
        WRITE_ATTEMPTS.touch(exist_ok=False)
    finally:
        os.umask(inherited)
    os.environ.pop(TOKEN_ENV, None)
    original_record = LabDriver._record

    def record(driver, kind, device, argv):
        # Count at the existing mutation boundary. Store no command or endpoint data.
        with WRITE_ATTEMPTS.open("ab") as stream:
            stream.write(b"write\n")
        return original_record(driver, kind, device, argv)

    LabDriver._record = record
    sys.argv = [
        "c4", "serve", "--build", "--monitor", "--bind", "127.0.0.1",
        "--operator-token-file", str(PRIVATE / "operator"),
        "--recovery-token-file", str(PRIVATE / "recovery"),
        "--audit-log", str(PRIVATE / "audit.jsonl"), "--store", str(PRIVATE / "store"),
    ]
    return c4.main()


def check():
    tokens = {role: (PRIVATE / role).read_text(encoding="ascii") for role in ("operator", "recovery")}
    assert tokens["operator"] != tokens["recovery"]
    for role in tokens:
        info = (PRIVATE / role).stat()
        assert (info.st_uid, stat.S_IMODE(info.st_mode), info.st_nlink) == (os.geteuid(), 0o600, 1)
    assert stat.S_IMODE(PRIVATE.stat().st_mode) == 0o700

    def request(method, path, role="operator", data=None, authorization=None):
        payload = json.dumps(data) if data is not None else None
        values = authorization if authorization is not None else (
            [f"Bearer {tokens[role]}"] if role is not None else [])
        conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=45)
        try:
            conn.putrequest(method, path)
            for value in values:
                conn.putheader("Authorization", value)
            if payload is not None:
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(payload)))
            conn.endheaders(payload.encode("ascii") if payload is not None else None)
            response = conn.getresponse()
            raw = response.read().decode("utf-8")
            assert all(token not in raw for token in tokens.values())
            return response.status, json.loads(raw)
        finally:
            conn.close()

    def writes():
        return len(WRITE_ATTEMPTS.read_bytes().splitlines())

    def operations():
        return sorted(path.name for path in (PRIVATE / "store/operations").glob("*.json"))

    before_writes, before_ops = writes(), operations()
    assert before_writes > 0 and len(before_ops) == 1  # prove the witness observed initial writes
    status, operator = request("GET", "/state")
    assert status == 200 and operator["in_sync"]
    status, recovery = request("GET", "/state", "recovery")
    assert (status, recovery) == (200, {field: operator[field] for field in STATE_FIELDS})

    status, plan = request("POST", "/plan", data={"intent": "baseline"})
    assert status == 200 and plan["principal"] == "operator" and plan["writes"] == 0 and not plan["changes"]
    plan_id = plan["id"]
    plan_path = f"/plans/{plan_id}"
    plan_file = PRIVATE / "store/plans" / f"{plan_id}.json"
    saved_plan = plan_file.read_bytes()

    for method, path, role, body, header, expected in (
        ("GET", "/state", None, None, None, 401),
        ("GET", "/state", None, None, ["Bearer " + secrets.token_urlsafe(32)], 401),
        ("GET", "/state", None, None, ["Basic " + tokens["operator"]], 401),
        ("GET", "/state", None, None, ["Bearer " + token for token in tokens.values()], 401),
        ("POST", "/plan", "recovery", {"intent": "baseline"}, None, 403),
        ("POST", "/plan", "operator", {"intent": "baseline", "role": "c5"}, None, 404),
        ("POST", "/apply", "recovery", {"plan_id": plan_id, "origin": "operator"}, None, 403),
        ("POST", "/apply", "operator", {"plan_id": plan_id, "origin": "c5"}, None, 403),
        ("GET", plan_path, "recovery", None, None, 403),
        ("GET", "/operations/" + before_ops[0].removesuffix(".json"), "recovery", None, None, 403),
        ("POST", "/apply", "operator", None, None, 400),
        ("DELETE", "/plan", "operator", None, None, 405),
    ):
        status, response = request(method, path, role, body, header)
        assert status == expected, (method, path, status, response)
    assert writes() == before_writes and operations() == before_ops and plan_file.read_bytes() == saved_plan
    assert request("GET", "/state", "recovery") == (200, recovery)

    status, op = request("POST", "/apply", data={"plan_id": plan_id})
    assert status == 200 and op["status"] == "succeeded" and op["write_count"] == 0
    assert op["origin"] == op["principal"] == "operator"
    assert request("GET", "/operations/" + op["id"])[0] == 200
    assert request("GET", plan_path)[1]["status"] == "applied"
    assert request("POST", "/apply", data={"plan_id": plan_id})[0] == 409
    assert writes() == before_writes and request("GET", "/state", "recovery") == (200, recovery)
    audit = (PRIVATE / "audit.jsonl").read_text(encoding="utf-8")
    assert all(token not in audit for token in tokens.values())
    print(json.dumps({"baseline_write_attempts": before_writes,
                      "final_write_attempts": writes(),
                      "rejected_request_writes": 0,
                      "state": recovery, "before_operations": before_ops,
                      "final_operations": operations(), "status": "pass"}))
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        sys.exit(start())
    if sys.argv[1:] == ["check"]:
        sys.exit(check())
    sys.exit("expected start or check")
