"""Loopback-only HTTP entry point for ADR-006's local validation operation."""

import hashlib
import hmac
import json
import re
import socket
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import TCPServer

from .validation import INTENTS, IntentUnavailable


TOKEN_ENV = "TERAS_HUB_MANAGEMENT_TOKEN"
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{32,128}")
LISTENERS = {"127.0.0.1": socket.AF_INET, "::1": socket.AF_INET6}
DEVICES = frozenset({"s1", "s2", "l1", "l2", "l3"})
OPERATIONS = frozenset({"validate_intent"})
C4_UNAVAILABLE = frozenset({"read", "plan", "apply", "verify"})
REQUIRED_FIELDS = {"device", "operation"}
REQUEST_FIELDS = REQUIRED_FIELDS | {"intent"}
MAX_REQUEST_BYTES = 4096


class ConfigurationError(ValueError):
    """Fixed startup error safe to display."""


class TokenAuth:
    def __init__(self, token):
        if not isinstance(token, str) or not TOKEN_FORMAT.fullmatch(token):
            raise ConfigurationError(f"{TOKEN_ENV} must contain a generated URL-safe token")
        self._digest = hashlib.sha256(token.encode("ascii")).digest()

    def accepts(self, headers):
        candidate = bearer_digest(headers)
        return candidate is not None and self.matches_digest(candidate)

    def matches_digest(self, candidate):
        return hmac.compare_digest(candidate, self._digest)


def bearer_digest(headers):
    values = headers.get_all("Authorization", [])
    if len(values) != 1:
        return None
    scheme, _, value = values[0].partition(" ")
    if scheme.lower() != "bearer" or not TOKEN_FORMAT.fullmatch(value):
        return None
    return hashlib.sha256(value.encode("ascii")).digest()


class Audit:
    def __init__(self, path):
        self.path = path

    def record(self, event):
        # Callers choose fixed event names. Requests, headers, validator output
        # and exception objects are never included.
        timestamp = datetime.now(timezone.utc).isoformat()
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"timestamp": timestamp, "event": event}) + "\n")


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


class ManagementHandler(BaseHTTPRequestHandler):
    server_version = "TerasManagement"
    sys_version = ""

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPRequestHandler can pass raw request text into these arguments.
        self.reject(code, "invalid_http_request")

    def reply(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.close_connection = True
        self.send_response(code)
        self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if code == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        if code == 405:
            self.send_header("Allow", "POST")
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def audit(self, event):
        try:
            self.server.audit.record(event)
        except OSError:
            self.reply(503, {"error": "audit_unavailable"})
            return False
        return True

    def reject(self, status, reason):
        if self.audit(reason):
            self.reply(status, {"error": reason})
        return False

    def parse_request(self):
        if not super().parse_request():
            return False
        if not self.server.auth.accepts(self.headers):
            return self.reject(401, "authentication_failed")
        if not self.audit("authentication_succeeded"):
            return False
        if self.requestline.split()[1] != "/management":
            return self.reject(404, "route_rejected")
        if self.command != "POST":
            return self.reject(405, "method_rejected")
        return True

    def read_request(self):
        lengths = self.headers.get_all("Content-Length", [])
        types = self.headers.get_all("Content-Type", [])
        if (self.headers.get("Transfer-Encoding") is not None or self.headers.get("Expect") is not None
                or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0])
                or len(types) != 1 or self.headers.get_content_type() != "application/json"):
            raise ValueError
        size = int(lengths[0])
        if not 0 < size <= MAX_REQUEST_BYTES:
            raise ValueError
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError
        data = json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields)
        if (type(data) is not dict or not REQUIRED_FIELDS <= data.keys() <= REQUEST_FIELDS
                or any(type(value) is not str for value in data.values())):
            raise ValueError
        return data

    def do_POST(self):
        try:
            request = self.read_request()
        except (OSError, RecursionError, ValueError):
            self.reject(400, "malformed_request")
            return
        if request["device"] not in DEVICES:
            self.reject(403, "device_rejected")
            return
        operation = request["operation"]
        if operation in C4_UNAVAILABLE:
            self.reject(501, "c4_operation_unavailable")
            return
        if operation not in OPERATIONS:
            self.reject(403, "operation_rejected")
            return
        intent = request.get("intent")
        if intent not in INTENTS:
            self.reject(400, "intent_rejected")
            return
        try:
            fingerprint = self.server.validator.validate_intent(intent)
        except IntentUnavailable:
            self.reject(503, "approved_intent_unavailable")
            return
        except Exception:
            self.reject(503, "validation_unavailable")
            return
        if fingerprint is None:
            self.reject(422, "invalid_intent")
            return
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            self.reject(503, "validation_unavailable")
            return
        if self.audit("validation_succeeded"):
            self.reply(200, {"valid": True, "fingerprint": fingerprint})


class ManagementServer(HTTPServer):
    allow_reuse_address = False

    def __init__(self, address, port, auth, validator, audit):
        if address not in LISTENERS:
            raise ConfigurationError("listener must be 127.0.0.1 or ::1")
        if type(port) is not int or not 0 <= port <= 65535:
            raise ConfigurationError("invalid listener port")
        if type(auth) is not TokenAuth or not callable(getattr(validator, "validate_intent", None)):
            raise ConfigurationError("authentication and local validation are required")
        self.address_family = LISTENERS[address]
        self.auth = auth
        self.validator = validator
        self.audit = audit
        super().__init__((address, port), ManagementHandler)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        # Avoid HTTPServer's reverse DNS lookup for the listener name.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        try:
            self.audit.record("request_failed")
        except OSError:
            pass
