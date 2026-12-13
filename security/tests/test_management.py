import contextlib
import hashlib
import http.client
import io
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from security.__main__ import main
from security.service import DEVICES, OPERATIONS, TOKEN_ENV, Audit, ConfigurationError, ManagementServer, TokenAuth
from security.validation import INTENTS, ROOT, C1Validation, IntentUnavailable


TOKEN = secrets.token_urlsafe(32)
FINGERPRINT = hashlib.sha256(b"mocked C1 result").hexdigest()
REQUEST = {"device": "l1", "operation": "validate_intent", "intent": "baseline"}


@contextlib.contextmanager
def serve(address, validator, audit):
    with ManagementServer(address, 0, TokenAuth(TOKEN), validator, audit) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(2)


def request(server, data=REQUEST, *, token=TOKEN, path="/management", method="POST"):
    connection = http.client.HTTPConnection(server.server_address[0], server.server_port, timeout=5)
    try:
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read()), dict(response.getheaders())
    finally:
        connection.close()


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.audit = Audit(self.directory / "audit.jsonl")
        self.validator = Mock(spec=C1Validation)
        self.validator.validate_intent.return_value = FINGERPRINT
        self.server = self.enterContext(serve("127.0.0.1", self.validator, self.audit))

    def events(self):
        rows = [json.loads(line) for line in self.audit.path.read_text().splitlines()]
        self.assertTrue(all(set(row) == {"event", "timestamp"} and row["timestamp"].endswith("+00:00")
                            for row in rows))
        return [row["event"] for row in rows]

    def test_missing_and_incorrect_credentials_leave_operation_untouched(self):
        for token in (None, "", secrets.token_urlsafe(32)):
            with self.subTest(token_provided=token is not None):
                code, body, headers = request(self.server, token=token)
                self.assertEqual((code, body, headers["WWW-Authenticate"]),
                                 (401, {"error": "authentication_failed"}, "Bearer"))
        self.assertEqual(self.validator.mock_calls, [])
        self.assertEqual(self.events(), ["authentication_failed"] * 3)

    def test_correct_token_allows_only_catalogued_validation(self):
        code, result, headers = request(self.server)
        self.assertEqual((code, result), (200, {"valid": True, "fingerprint": FINGERPRINT}))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.validator.validate_intent.assert_called_once_with("baseline")
        self.assertEqual(self.events(), ["authentication_succeeded", "validation_succeeded"])

    def test_query_token_is_ignored_and_queries_are_outside_the_route(self):
        path = f"/management?token={TOKEN}"
        self.assertEqual(request(self.server, token=None, path=path)[0], 401)
        self.assertEqual(request(self.server, path=path)[0], 404)
        self.assertNotIn(TOKEN, self.audit.path.read_text())
        self.assertEqual(self.validator.mock_calls, [])

    def test_duplicate_authorization_is_refused_even_with_a_correct_value(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.putrequest("POST", "/management")
        connection.putheader("Authorization", "Bearer " + TOKEN)
        connection.putheader("Authorization", "Bearer " + secrets.token_urlsafe(32))
        connection.putheader("Content-Length", "0")
        connection.endheaders()
        with connection.getresponse() as response:
            self.assertEqual(response.status, 401)
        self.assertEqual(self.validator.mock_calls, [])

    def test_unknown_routes_and_methods_do_not_expose_management(self):
        self.assertEqual(request(self.server, method="GET", token=None)[0], 401)
        self.assertEqual(request(self.server, method="GET")[0], 405)
        self.assertEqual(request(self.server, path="/health")[0], 404)
        self.assertEqual(self.validator.mock_calls, [])

    def test_allowlists_match_intent_and_refuse_unknown_devices_and_operations(self):
        intent = yaml.safe_load((ROOT / INTENTS["baseline"]).read_text(encoding="utf-8"))
        self.assertEqual(DEVICES, {device["name"] for device in intent["devices"]})
        self.assertEqual(OPERATIONS, {"validate_intent"})
        self.assertEqual(request(self.server, dict(REQUEST, device="unknown-device"))[:2],
                         (403, {"error": "device_rejected"}))
        self.assertEqual(request(self.server, dict(REQUEST, operation="echo demo"))[:2],
                         (403, {"error": "operation_rejected"}))
        self.assertEqual(self.validator.mock_calls, [])

    def test_unavailable_c4_operations_never_invoke_the_validator_or_a_helper(self):
        with patch("automation.validate.subprocess.run") as subprocess_call:
            for operation in ("read", "plan", "apply", "verify"):
                self.assertEqual(request(self.server, dict(REQUEST, operation=operation))[:2],
                                 (501, {"error": "c4_operation_unavailable"}))
            self.assertEqual(request(self.server, {"device": "s1", "operation": "apply"})[0], 501)
            for path in ("/read", "/plan", "/apply", "/verify"):
                self.assertEqual(request(self.server, path=path)[0], 404)
        self.assertEqual(self.validator.mock_calls, [])
        subprocess_call.assert_not_called()
        self.assertEqual(self.events().count("c4_operation_unavailable"), 5)

    def test_rejects_malformed_requests_arguments_and_shell_fields(self):
        invalid = (
            b"{",
            b'{"device":"l1","device":"s1","operation":"validate_intent","intent":"baseline"}',
            b"[" * 2400,
            ["l1", "validate_intent", "baseline"],
            dict(REQUEST, device=["l1"]),
            dict(REQUEST, args=["arbitrary-argument"]),
            dict(REQUEST, command="echo demo"),
            dict(REQUEST, executable="shell"),
            dict(REQUEST, intent="a" * 4096),
        )
        with patch("automation.validate.subprocess.run") as subprocess_call:
            for case in invalid:
                self.assertEqual(request(self.server, case)[:2], (400, {"error": "malformed_request"}))
        subprocess_call.assert_not_called()
        self.assertEqual(self.validator.mock_calls, [])

    def test_traversal_and_raw_file_paths_never_reach_c1(self):
        for intent in ("../intent/teras-hub.yaml", "intent/teras-hub.yaml", "/intent/teras-hub.yaml",
                       "..\\intent\\teras-hub.yaml", "%2e%2e/intent/teras-hub.yaml"):
            self.assertEqual(request(self.server, dict(REQUEST, intent=intent))[:2],
                             (400, {"error": "intent_rejected"}))
        self.assertEqual(self.validator.mock_calls, [])

    def test_invalid_intent_and_unavailable_validator_fail_closed(self):
        self.validator.validate_intent.return_value = None
        self.assertEqual(request(self.server, dict(REQUEST, intent="invalid-example"))[:2],
                         (422, {"error": "invalid_intent"}))
        self.validator.validate_intent.assert_called_once_with("invalid-example")
        self.validator.validate_intent.reset_mock()
        self.validator.validate_intent.side_effect = IntentUnavailable
        self.assertEqual(request(self.server)[:2], (503, {"error": "approved_intent_unavailable"}))
        self.validator.validate_intent.assert_called_once_with("baseline")

    def test_audit_unavailable_prevents_validation(self):
        with patch.object(self.audit, "record", side_effect=OSError(TOKEN)):
            self.assertEqual(request(self.server)[:2], (503, {"error": "audit_unavailable"}))
        self.assertEqual(self.validator.mock_calls, [])

    def test_secret_redaction_covers_validator_errors_and_default_http_errors(self):
        self.validator.validate_intent.side_effect = RuntimeError(f"Authorization: Bearer {TOKEN}")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code, result, headers = request(self.server)
            self.assertEqual((code, result), (503, {"error": "validation_unavailable"}))
            with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) as connection:
                connection.sendall(f"GET / HTTP/{TOKEN}\r\n\r\n".encode())
                response = connection.makefile("rb").read()
        for printed in (self.audit.path.read_text(), output.getvalue(), response.decode("utf-8"),
                        json.dumps(result), str(headers)):
            self.assertNotIn(TOKEN, printed)
            self.assertNotIn("Authorization: Bearer", printed)


class StartupAndBindingTests(unittest.TestCase):
    def test_invalid_configuration_never_creates_a_server(self):
        for env in ({}, {TOKEN_ENV: ""}, {TOKEN_ENV: "placeholder"}):
            with self.subTest(configured=bool(env)), patch.dict(os.environ, env, clear=True):
                with patch("sys.argv", ["security"]), patch("security.__main__.ManagementServer") as server:
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        self.assertEqual(main(), 1)
                    self.assertIn(TOKEN_ENV, stderr.getvalue())
                    server.assert_not_called()

    def test_invalid_token_does_not_appear_in_exceptions(self):
        invalid = TOKEN + "!"
        with self.assertRaises(ConfigurationError) as error:
            TokenAuth(invalid)
        self.assertNotIn(TOKEN, str(error.exception))

    def test_startup_removes_token_before_the_listener_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audit.jsonl"
            args = ["security", "--audit-log", str(path)]
            output = io.StringIO()
            with (patch("sys.argv", args), patch.dict(os.environ, {TOKEN_ENV: TOKEN}),
                  patch("security.__main__.shutil.which", return_value="yanglint"),
                  patch("security.__main__.signal.signal"),
                  patch("security.__main__.ManagementServer") as listener,
                  contextlib.redirect_stdout(output)):
                running = listener.return_value.__enter__.return_value
                running.serve_forever.side_effect = lambda: self.assertNotIn(TOKEN_ENV, os.environ)
                self.assertEqual(main(), 0)
            events = [json.loads(line)["event"] for line in path.read_text().splitlines()]
            self.assertEqual(events, ["service_started", "service_stopped"])
            self.assertNotIn(TOKEN, output.getvalue() + path.read_text())

    def test_denies_wildcards_tenant_addresses_and_missing_auth(self):
        for address in ("0.0.0.0", "::", "10.3.1.10", "fd00:4903:1::10", "localhost", "::ffff:127.0.0.1"):
            with self.subTest(address=address), self.assertRaises(ConfigurationError):
                ManagementServer(address, 0, TokenAuth(TOKEN), Mock(spec=C1Validation), Mock(spec=Audit))
        with self.assertRaises(ConfigurationError):
            ManagementServer("127.0.0.1", 0, None, Mock(spec=C1Validation), Mock(spec=Audit))

    def test_binds_real_ipv4_loopback(self):
        with serve("127.0.0.1", Mock(spec=C1Validation), Mock(spec=Audit)) as server:
            self.assertEqual(server.socket.getsockname()[0], "127.0.0.1")
            self.assertEqual(server.socket.family, socket.AF_INET)
            self.assertEqual(request(server, token=None)[0], 401)

    def test_binds_real_ipv6_loopback_with_authentication(self):
        if not socket.has_ipv6:
            self.skipTest("host has no IPv6 support")
        try:
            with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
                probe.bind(("::1", 0))
        except OSError:
            self.skipTest("host has no routable IPv6 loopback socket")
        validator = Mock(spec=C1Validation)
        validator.validate_intent.return_value = FINGERPRINT
        with serve("::1", validator, Mock(spec=Audit)) as server:
            self.assertEqual(server.socket.getsockname()[0], "::1")
            self.assertEqual(server.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY), 1)
            self.assertEqual(request(server, token=None)[0], 401)
            self.assertEqual(request(server)[0], 200)
        validator.validate_intent.assert_called_once_with("baseline")

    def test_placeholder_contains_no_usable_token(self):
        placeholder = (ROOT / "security/.env.example").read_text().strip()
        name, value = placeholder.split("=", 1)
        self.assertEqual(name, TOKEN_ENV)
        with self.assertRaises(ConfigurationError):
            TokenAuth(value)


class ValidationTests(unittest.TestCase):
    def test_c1_receives_only_a_private_snapshot_of_the_catalogued_file(self):
        with patch("security.validation.validate") as validate:
            def check_snapshot(path):
                self.assertNotEqual(path, ROOT / INTENTS["baseline"])
                self.assertEqual(path.read_bytes(), (ROOT / INTENTS["baseline"]).read_bytes())
                return True, "", FINGERPRINT

            validate.side_effect = check_snapshot
            self.assertEqual(C1Validation().validate_intent("baseline"), FINGERPRINT)
            validate.assert_called_once()
            self.assertFalse(validate.call_args.args[0].exists())

    def test_symlink_escape_never_reaches_c1(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "checkout"
            target = base / "outside.yaml"
            target.write_text("test fixture", encoding="utf-8")
            link = root / INTENTS["baseline"]
            link.parent.mkdir(parents=True)
            try:
                link.symlink_to(target)
            except (NotImplementedError, OSError):
                self.skipTest("host does not permit creating test symlinks")
            with patch("security.validation.validate") as validate:
                with serve("127.0.0.1", C1Validation(root), Audit(base / "audit.jsonl")) as server:
                    self.assertEqual(request(server)[:2], (503, {"error": "approved_intent_unavailable"}))
                validate.assert_not_called()

    @unittest.skipUnless(shutil.which("yanglint"), "requires the real C1 yanglint dependency")
    def test_real_c1_accepts_valid_intent_and_refuses_invalid_intent_over_http(self):
        fixtures = [ROOT / intent for intent in INTENTS.values()]
        original_bytes = [path.read_bytes() for path in fixtures]
        with tempfile.TemporaryDirectory() as directory:
            audit = Audit(Path(directory) / "audit.jsonl")
            with (serve("127.0.0.1", C1Validation(), audit) as server,
                  patch("automation.validate.subprocess.run", wraps=subprocess.run) as helper):
                code, payload, _ = request(server)
                self.assertEqual(code, 200)
                self.assertTrue(payload["valid"])
                self.assertRegex(payload["fingerprint"], r"^[0-9a-f]{64}$")
                self.assertEqual(request(server, dict(REQUEST, intent="invalid-example"))[:2],
                                 (422, {"error": "invalid_intent"}))
                self.assertEqual(helper.call_count, 2)
                for call in helper.call_args_list:
                    self.assertEqual(call.args[0][:3], ["yanglint", "-t", "config"])
                    self.assertFalse(call.kwargs.get("shell", False))
            self.assertEqual([path.read_bytes() for path in fixtures], original_bytes)
            self.assertEqual([row["event"] for row in map(json.loads, audit.path.read_text().splitlines())],
                             ["authentication_succeeded", "validation_succeeded",
                              "authentication_succeeded", "invalid_intent"])
