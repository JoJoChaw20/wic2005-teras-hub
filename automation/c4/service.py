"""C4 change service over HTTP (ADR-004 endpoints, ADR-006 access rules).

GET  /state              managed readback, both fingerprints, in-sync flag
POST /plan               {"intent": "<catalog name>"}  read-only; returns plan with ID
POST /apply              {"plan_id": "...", "origin": "operator"|"c5"}  locked; returns operation
GET  /plans/<id>         a recorded plan
GET  /operations/<id>    steps, writes, verification, rollback

Loopback only; every request needs the C6 bearer token (same variable and checks).
Clients choose an intent *name* from a catalog fixed at startup, never a path.
"""
import json
import re
import socket
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

from automation.c4.engine import Rejected
from security.service import LISTENERS, TokenAuth, unique_fields

MAX_BODY = 4096
ID = re.compile(r"(plan|op)-[0-9a-f]{12}")


class Audit:
    """Fixed event names plus server-generated IDs only; never request bodies or tokens."""

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()

    def record(self, event, **ids):
        line = dict(timestamp=datetime.now(timezone.utc).isoformat(), event=event, **ids)
        with self.lock, self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(line) + "\n")


class Handler(BaseHTTPRequestHandler):
    server_version = "TerasC4"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.reply(code, {"error": "invalid_http_request"})

    def reply(self, code, payload):
        body = json.dumps(payload, indent=1).encode()
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        if code == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        self.end_headers()
        self.wfile.write(body)

    def authorised(self):
        if self.server.auth.accepts(self.headers):
            return True
        self.server.audit.record("c4_authentication_failed")
        self.reply(401, {"error": "authentication_failed"})
        return False

    def body(self):
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or not lengths[0].isdigit() or not 0 < int(lengths[0]) <= MAX_BODY
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding") is not None):
            raise ValueError
        data = json.loads(self.rfile.read(int(lengths[0])).decode(), object_pairs_hook=unique_fields)
        if type(data) is not dict or any(type(v) is not str for v in data.values()):
            raise ValueError
        return data

    def run(self, event, fn, **ids):
        try:
            result = fn()
        except Rejected as error:
            self.server.audit.record(f"{event}_rejected", reason=error.code, **ids)
            self.reply(error.status, {"error": error.code, "detail": error.detail})
            return
        except Exception:  # noqa: BLE001 - fixed reply, no internals to the client
            self.server.audit.record(f"{event}_failed", **ids)
            self.reply(503, {"error": "device_read_failed"})
            return
        return result

    def do_GET(self):
        if not self.authorised():
            return
        path = self.path
        engine = self.server.engine
        if path == "/state":
            name = engine.active_intent[0] if engine.active_intent else "baseline"
            result = self.run("c4_state", lambda: engine.state(name))
            if result is not None:
                self.reply(200, result)
            return
        match = re.fullmatch(r"/(plans|operations)/([^/]+)", path)
        if match and ID.fullmatch(match.group(2)):
            record = engine.load(match.group(1), match.group(2))
            if record is not None:
                self.reply(200, record)
                return
            self.reply(404, {"error": "not_found"})
            return
        self.reply(404, {"error": "route_rejected"})

    def do_POST(self):
        if not self.authorised():
            return
        try:
            data = self.body()
        except (ValueError, UnicodeDecodeError, OSError):
            self.reply(400, {"error": "malformed_request"})
            return
        engine = self.server.engine
        if self.path == "/plan" and set(data) == {"intent"}:
            plan = self.run("c4_plan", lambda: engine.plan(data["intent"]))
            if plan is not None:
                self.server.audit.record("c4_plan_created", plan=plan["id"],
                                         changes=len(plan["changes"]))
                self.reply(200, plan)
            return
        if self.path == "/apply" and {"plan_id"} <= set(data) <= {"plan_id", "origin"}:
            origin = data.get("origin", "operator")
            if origin not in ("operator", "c5") or not ID.fullmatch(data["plan_id"]):
                self.reply(400, {"error": "malformed_request"})
                return
            op = self.run("c4_apply", lambda: engine.apply(data["plan_id"], origin),
                          plan=data["plan_id"])
            if op is not None:
                self.server.audit.record(f"c4_apply_{op['status']}", plan=op["plan_id"],
                                         operation=op["id"], writes=op["write_count"])
                self.reply(200 if op["status"] == "succeeded" else 500, op)
            return
        self.reply(404, {"error": "route_rejected"})


class ChangeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, port, auth, engine, audit):
        if address not in LISTENERS:
            raise ValueError("listener must be 127.0.0.1 or ::1")
        if type(auth) is not TokenAuth:
            raise ValueError("token authentication is required")
        self.address_family = LISTENERS[address]
        self.auth, self.engine, self.audit = auth, engine, audit
        super().__init__((address, port), Handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]
