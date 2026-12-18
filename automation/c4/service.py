"""Loopback C4 API with role admission and operator-owned change history."""

import json
import re
import socket
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

from automation.c4.auth import OPERATOR, RECOVERY, PrincipalAuth
from automation.c4.engine import Rejected
from security.service import LISTENERS, unique_fields

MAX_BODY = 4096
PLAN_ID = re.compile(r"plan-[0-9a-f]{12}")
RECORD_ROUTE = re.compile(r"/(?:plans/plan-|operations/op-)[0-9a-f]{12}")
ROUTES = {
    "/state": ("GET", frozenset({OPERATOR, RECOVERY})),
    "/plan": ("POST", frozenset({OPERATOR})),
    "/apply": ("POST", frozenset({OPERATOR})),
}
HISTORY_ACCESS = "GET", frozenset({OPERATOR})
RECOVERY_STATE_FIELDS = ("intent_fingerprint", "observed_fingerprint", "in_sync")


class Audit:
    """Record fixed events, trusted role labels and server-generated record IDs."""

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()

    def record(self, event, **fields):
        line = dict(timestamp=datetime.now(timezone.utc).isoformat(), event=event, **fields)
        with self.lock, self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(line) + "\n")


class Handler(BaseHTTPRequestHandler):
    server_version = "TerasC4"
    sys_version = ""

    def setup(self):
        self.request.settimeout(10)
        self.principal = None
        super().setup()

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.reject(code, "invalid_http_request")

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
        if code == 405:
            self.send_header("Allow", self.allowed_method)
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def audit(self, event, **fields):
        try:
            self.server.audit.record(event, principal=self.principal, **fields)
        except OSError:
            self.reply(503, {"error": "audit_unavailable"})
            return False
        return True

    def reject(self, status, reason):
        if self.audit(f"c4_{reason}"):
            self.reply(status, {"error": reason})
        return False

    def parse_request(self):
        if not super().parse_request():
            return False
        if self.headers.defects:
            return self.reject(400, "invalid_http_request")
        self.principal = self.server.auth.authenticate(self.headers)
        if self.principal is None:
            return self.reject(401, "authentication_failed")
        # BaseHTTPRequestHandler normalizes leading slashes, so use the raw target.
        path = self.requestline.split()[1]
        route = ROUTES.get(path)
        if RECORD_ROUTE.fullmatch(path):
            path = path.rsplit("/", 1)[0] + "/{id}"
            route = HISTORY_ACCESS
        if route is None:
            return self.reject(404, "route_rejected")
        self.allowed_method, principals = route
        if self.principal not in principals:
            return self.reject(403, "authorization_failed")
        if self.command != self.allowed_method:
            return self.reject(405, "method_rejected")
        if self.headers.get("Transfer-Encoding") is not None or self.headers.get("Expect") is not None:
            return self.reject(400, "malformed_request")
        return self.audit("c4_request_admitted", route=path)

    def body(self):
        lengths = self.headers.get_all("Content-Length", [])
        types = self.headers.get_all("Content-Type", [])
        if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0])
                or len(types) != 1 or self.headers.get_content_type() != "application/json"):
            raise ValueError
        size = int(lengths[0])
        if not 0 < size <= MAX_BODY:
            raise ValueError
        payload = self.rfile.read(size)
        if len(payload) != size:
            raise ValueError
        data = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_fields)
        if type(data) is not dict or any(type(v) is not str for v in data.values()):
            raise ValueError
        return data

    def run(self, event, fn):
        try:
            return fn()
        except Rejected as error:
            if self.audit(f"{event}_rejected", reason=error.code):
                self.reply(error.status, {"error": error.code})
        except Exception:  # fixed response for validation, read or store failures
            if self.audit(f"{event}_failed"):
                self.reply(503, {"error": "device_read_failed"})
        return None

    def do_GET(self):
        engine = self.server.engine
        if self.path == "/state":
            name = engine.active_intent[0] if engine.active_intent else "baseline"

            def state():
                result = engine.state(name)
                if self.principal == RECOVERY:
                    return {field: result[field] for field in RECOVERY_STATE_FIELDS}
                return result

            result = self.run("c4_state", state)
            if result is not None:
                self.reply(200, result)
            return
        _, kind, record_id = self.path.split("/")

        def owned_record():
            record = engine.load_for(kind, record_id, self.principal)
            if record is None:
                raise Rejected("not_found", status=404)
            return record

        record = self.run("c4_history", owned_record)
        if record is not None:
            self.reply(200, record)

    def do_POST(self):
        try:
            data = self.body()
        except (OSError, RecursionError, ValueError):
            self.reject(400, "malformed_request")
            return
        engine = self.server.engine
        if self.path == "/plan" and set(data) == {"intent"}:
            plan = self.run("c4_plan", lambda: engine.plan(data["intent"]))
            if plan is not None and self.audit("c4_plan_created", plan=plan["id"], changes=len(plan["changes"])):
                self.reply(200, plan)
            return
        if self.path == "/apply" and {"plan_id"} <= data.keys() <= {"plan_id", "origin"}:
            if not PLAN_ID.fullmatch(data["plan_id"]):
                self.reject(400, "malformed_request")
                return
            if data.get("origin", self.principal) != self.principal:
                self.reject(403, "authorization_failed")
                return
            op = self.run("c4_apply", lambda: engine.apply(data["plan_id"], origin=self.principal,
                                                          principal=self.principal))
            if op is not None and self.audit(f"c4_apply_{op['status']}", plan=op["plan_id"],
                                            operation=op["id"], writes=op["write_count"]):
                self.reply(200 if op["status"] == "succeeded" else 500, op)
            return
        self.reject(404, "route_rejected")


class ChangeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, port, auth, engine, audit):
        if address not in LISTENERS:
            raise ValueError("listener must be 127.0.0.1 or ::1")
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("invalid listener port")
        if type(auth) is not PrincipalAuth:
            raise ValueError("C4 principal authentication is required")
        self.address_family = LISTENERS[address]
        self.auth, self.engine, self.audit = auth, engine, audit
        super().__init__((address, port), Handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        try:
            self.audit.record("c4_request_failed")
        except OSError:
            pass
