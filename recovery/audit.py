"""Local JSON Lines audit and an optional loopback alert webhook."""

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer


class AuditLog:
    def __init__(self, directory, environment, wall=time.time):
        self.directory = directory
        self.environment = environment
        self.wall = wall
        self.lock = threading.Lock()

    def write(self, filename, operation_id, event, reason):
        record = {
            "timestamp": datetime.fromtimestamp(self.wall(), timezone.utc).isoformat(),
            "environment": self.environment,
            "operation_id": operation_id,
            "event": event,
            "reason": reason,
        }
        with self.lock, (self.directory / filename).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")

    def audit(self, operation_id, event, reason):
        self.write("audit.jsonl", operation_id, event, reason)

    def alert(self, operation_id, reason):
        self.write("alerts.jsonl", operation_id, "alert", reason)


def webhook_server(log, port):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/alerts":
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    raise ValueError
                payload = json.loads(self.rfile.read(length))
                status = payload["status"]
                if status not in ("firing", "resolved"):
                    raise ValueError
            except (KeyError, TypeError, ValueError, OSError):
                self.send_error(400)
                return
            # Store only known fields. Grafana labels and annotations may contain secrets.
            log.alert(uuid.uuid4().hex, f"webhook_{status}")
            self.send_response(204)
            self.end_headers()

    return HTTPServer(("127.0.0.1", port), Handler)
