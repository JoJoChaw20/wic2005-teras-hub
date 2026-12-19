"""Readback contention must not hide other errors or replay a mutation."""

import io
import json
from contextlib import redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import phase4_live_acceptance as acceptance


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        self.sleeps.append(duration)
        self.now += duration


def connection(status, value):
    conn = Mock()
    conn.getresponse.return_value.status = status
    conn.getresponse.return_value.read.return_value = json.dumps(value).encode()
    return conn


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        clock_patch = patch.object(acceptance, "time", SimpleNamespace(
            monotonic=self.clock.monotonic, sleep=self.clock.sleep))
        clock_patch.start()
        self.addCleanup(clock_patch.stop)

    def test_busy_read_retries_and_logs_without_credentials(self):
        connections = [connection(409, {"error": "writer_busy"}) for _ in range(2)]
        connections.append(connection(200, {"managed": {"rule": "unchanged"}}))
        output = io.StringIO()
        with patch.object(acceptance.http.client, "HTTPConnection", side_effect=connections) as factory:
            with redirect_stdout(output):
                status, body = acceptance.request("/state", "dummy-secret")
        self.assertEqual((status, body), (200, {"managed": {"rule": "unchanged"}}))
        self.assertEqual(factory.call_count, 3)
        for conn in connections:
            conn.close.assert_called_once()
            self.assertEqual(conn.request.call_args.args[:2], ("GET", "/state"))
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([event["attempt"] for event in events], [1, 2])
        self.assertTrue(all(event["check"] == "readback_retry" for event in events))
        self.assertNotIn("dummy-secret", output.getvalue())
        self.assertNotIn("Authorization", output.getvalue())

    def test_recovery_readback_can_retry(self):
        connections = [connection(409, {"error": "writer_busy"}), connection(200, {"scope": "in_sync"})]
        with patch.object(acceptance.http.client, "HTTPConnection", side_effect=connections):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(acceptance.request("/recovery/state", "dummy"), (200, {"scope": "in_sync"}))

    def test_persistent_contention_stops_at_deadline(self):
        connections = []

        def busy(*args, **kwargs):
            self.assertGreater(kwargs["timeout"], 0)
            self.assertLessEqual(kwargs["timeout"], 0.5)
            conn = connection(409, {"error": "writer_busy"})
            connections.append(conn)
            return conn

        with patch.object(acceptance, "READBACK_BUDGET", 0.5):
            with patch.object(acceptance.http.client, "HTTPConnection", side_effect=busy):
                with redirect_stdout(io.StringIO()):
                    with self.assertRaisesRegex(TimeoutError, "writer_busy"):
                        acceptance.request("/state", "dummy")
        self.assertAlmostEqual(self.clock.now, 0.5)
        self.assertTrue(connections)
        for conn in connections:
            conn.close.assert_called_once()

    def test_other_errors_are_returned_without_retry(self):
        for status, reason in ((401, "authentication_failed"), (403, "authorization_failed"),
                               (409, "stale_plan"), (503, "device_read_failed")):
            with self.subTest(status=status):
                conn = connection(status, {"error": reason})
                with patch.object(acceptance.http.client, "HTTPConnection", return_value=conn) as factory:
                    self.assertEqual(acceptance.request("/state", "dummy"), (status, {"error": reason}))
                factory.assert_called_once()
                conn.close.assert_called_once()
        self.assertEqual(self.clock.sleeps, [])

    def test_other_get_routes_are_not_retried(self):
        conn = connection(409, {"error": "writer_busy"})
        with patch.object(acceptance.http.client, "HTTPConnection", return_value=conn) as factory:
            self.assertEqual(acceptance.request("/operations/op-id", "dummy"), (409, {"error": "writer_busy"}))
        factory.assert_called_once()
        self.assertEqual(self.clock.sleeps, [])

    def test_posts_are_never_retried(self):
        for route in ("/plan", "/apply", "/recovery/operations"):
            with self.subTest(route=route):
                conn = connection(409, {"error": "writer_busy"})
                with patch.object(acceptance.http.client, "HTTPConnection", return_value=conn) as factory:
                    self.assertEqual(acceptance.request(route, "dummy", {}), (409, {"error": "writer_busy"}))
                factory.assert_called_once()
                self.assertEqual(conn.request.call_args.args[:2], ("POST", route))
                conn.close.assert_called_once()
        self.assertEqual(self.clock.sleeps, [])

    def test_transport_errors_propagate_without_retry(self):
        conn = Mock()
        conn.getresponse.side_effect = OSError("connection closed")
        with patch.object(acceptance.http.client, "HTTPConnection", return_value=conn) as factory:
            with self.assertRaises(OSError):
                acceptance.request("/state", "dummy")
        factory.assert_called_once()
        conn.close.assert_called_once()
        self.assertEqual(self.clock.sleeps, [])

    def test_malformed_response_is_not_retried(self):
        conn = connection(409, {})
        conn.getresponse.return_value.read.return_value = b"not JSON"
        with patch.object(acceptance.http.client, "HTTPConnection", return_value=conn) as factory:
            with self.assertRaises(json.JSONDecodeError):
                acceptance.request("/state", "dummy")
        factory.assert_called_once()
        conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
