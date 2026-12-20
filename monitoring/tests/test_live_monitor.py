import errno
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from comparison.probes import HTTP, services
from monitoring.live_history import HistoryError, read_history
from monitoring.live_monitor import LiveMonitor, ObservationStream
from monitoring.live_probe import (
    CLOCK_TOLERANCE_NS, MAX_FRAME, PIPE_BACKPRESSURE_EXIT, PROBES, ObservationRejected,
    Probe, Result, clock_sample, encode, main, observe_icmp, request_identity,
)
from monitoring.research_history import validate_report


LAB = uuid4().hex
WORKER = uuid4().hex


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.stream = ObservationStream(LAB, WORKER, clock_sample())

    def frame(self, sequence=1, lab=LAB, worker=WORKER):
        probe = PROBES[(sequence - 1) % len(PROBES)]
        started = clock_sample()
        return encode(probe, Result("timeout", connected=None if probe.port is None else False),
                      sequence, lab, worker, started=started, completed=clock_sample())

    def test_fragmented_and_multiple_observations_keep_bounded_latest_snapshot(self):
        first = self.frame()
        self.assertFalse(self.stream.feed(first[:20]))
        self.assertTrue(self.stream.feed(first[20:] + self.frame(2)))
        for sequence in range(3, 21):
            self.stream.feed(self.frame(sequence))
        self.assertEqual(self.stream.sequence, 20)
        self.assertEqual(len(self.stream.latest), len(PROBES))
        self.assertTrue(all(row["lab_generation"] == LAB for row in self.stream.latest.values()))

    def test_rejects_malformed_duplicate_and_oversized_frames(self):
        for frame in (b"{\n", b'{"sequence":1,"sequence":1}\n', b"x" * MAX_FRAME,
                      b"x" * MAX_FRAME + b"\n"):
            with self.subTest(frame=frame[:40]), self.assertRaises(ValueError):
                ObservationStream(LAB, WORKER, self.stream.previous).feed(frame)

    def test_rejects_gaps_old_generations_and_invalid_metadata(self):
        invalid_label = self.frame().replace(b'"family":4', b'"family":true')
        for frame in (self.frame(2), self.frame(lab=uuid4().hex), self.frame(worker=uuid4().hex),
                      invalid_label, self.frame().replace(b'"identity":null', b'"identity":"a2"')):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                self.stream.feed(frame)

    def test_rejects_completed_timestamp_before_monitor_started(self):
        frame = self.frame()
        self.stream.previous = clock_sample()
        with self.assertRaisesRegex(ObservationRejected, "timestamp order"):
            self.stream.feed(frame)

    def test_clock_tolerance_and_rejection_intervals(self):
        previous = (1_000_000_000, 10_000_000_000)
        started = (2_000_000_000, 11_000_000_000)
        completed = (3_000_000_000, 12_000_000_000)
        now = (4_000_000_000, 13_000_000_000)
        for interval, offset, expected in (
            ("probe", CLOCK_TOLERANCE_NS, None),
            ("probe", CLOCK_TOLERANCE_NS + 1, "during probe"),
            ("validation", CLOCK_TOLERANCE_NS + 1, "at validation"),
            ("previous", CLOCK_TOLERANCE_NS + 1, "between probes"),
        ):
            prior = (previous[0], previous[1] - offset) if interval == "previous" else previous
            end = (completed[0], completed[1] + offset) if interval == "probe" else completed
            read = (now[0], now[1] + offset) if interval == "validation" else now
            stream = ObservationStream(LAB, WORKER, prior)
            frame = encode(PROBES[0], Result("success", 0.5), 1, LAB, WORKER, started=started, completed=end)
            with self.subTest(interval=interval, offset=offset), patch("monitoring.live_probe.clock_sample", return_value=read):
                if expected is None:
                    self.assertTrue(stream.feed(frame))
                else:
                    with self.assertRaisesRegex(ObservationRejected, expected):
                        stream.feed(frame)
                    self.assertEqual(stream.sequence, 0)


class ProbeTests(unittest.TestCase):
    def test_tcp_classifies_endpoint_identity_and_invalid_http(self):
        for payload, result in (
            (b"HTTP/1.0 200 OK\r\n\r\na2", Result("success", identity="a2", connected=True)),
            (b"HTTP/1.0 200 OK\r\n\r\nb2", Result("unexpected_identity", identity="b2", connected=True)),
            (b"HTTP/1.0 200 OK\r\n\r\nother", Result("unexpected_identity", connected=True)),
            (b"HTTP/1.0 500 Error\r\n\r\na2", Result("invalid", connected=True)),
            (b"x" * 1025, Result("invalid", connected=True)),
        ):
            with self.subTest(payload=payload[:40]), patch("monitoring.live_probe.socket.socket") as factory:
                conn = factory.return_value.__enter__.return_value
                conn.recv.side_effect = [payload, b""]
                self.assertEqual(request_identity(Probe(6, 8080)), result)
                factory.assert_called_once_with(socket.AF_INET6, socket.SOCK_STREAM)
                conn.connect.assert_called_once_with(("fd00:4903:1::20", 8080))

    def test_tcp_connect_timeout_refusal_and_unknown_are_distinct(self):
        for error, outcome in ((TimeoutError(), "timeout"),
                               (ConnectionRefusedError(errno.ECONNREFUSED, "refused"), "failed"),
                               (OSError(errno.ENETUNREACH, "route unavailable"), "infrastructure_failure"),
                               (OSError(errno.EPERM, "permission"), "unknown")):
            with self.subTest(outcome=outcome), patch("monitoring.live_probe.socket.socket") as factory:
                conn = factory.return_value.__enter__.return_value
                conn.connect.side_effect = error
                self.assertEqual(request_identity(Probe(4, 8081)), Result(outcome, connected=False))
                self.assertGreater(conn.settimeout.call_args.args[0], 0)
                self.assertLessEqual(conn.settimeout.call_args.args[0], 2)

    def test_timeout_after_tcp_handshake_is_not_a_denied_connection(self):
        with patch("monitoring.live_probe.socket.socket") as factory:
            conn = factory.return_value.__enter__.return_value
            conn.recv.side_effect = TimeoutError
            self.assertEqual(request_identity(Probe(4, 8081)), Result("timeout", connected=True))

    def test_icmp_uses_fixed_bounded_command_and_reports_rtt(self):
        with patch("monitoring.live_probe.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout="64 bytes time=1.5 ms")
            self.assertEqual(observe_icmp(Probe(6, None)), Result("success", 1.5))
            args, kwargs = run.call_args
            self.assertEqual(args[0], ["ping", "-6", "-n", "-c", "1", "-W", "1", "-w", "1",
                                       "fd00:4903:1::20"])
            self.assertEqual(kwargs["timeout"], 2)
            for code, outcome in ((0, "invalid"), (1, "failed"), (2, "unknown")):
                run.return_value = subprocess.CompletedProcess([], code, stdout="")
                self.assertEqual(observe_icmp(Probe(4, None)), Result(outcome))
            run.side_effect = subprocess.TimeoutExpired([], 2)
            self.assertEqual(observe_icmp(Probe(4, None)), Result("timeout"))

    def test_worker_exits_on_backpressure_instead_of_skipping_a_frame(self):
        with (patch("monitoring.live_probe.signal.signal"),
              patch("monitoring.live_probe.sys.stdout.fileno", return_value=4),
              patch("monitoring.live_probe.os.set_blocking") as set_blocking,
              patch("monitoring.live_probe.observe_icmp", return_value=Result("timeout")),
              patch("monitoring.live_probe.os.write", side_effect=BlockingIOError) as write):
            self.assertEqual(main(LAB, WORKER), PIPE_BACKPRESSURE_EXIT)
            set_blocking.assert_called_once_with(4, False)
            write.assert_called_once()


class FixtureTests(unittest.TestCase):
    def test_occupied_temporary_port_rejects_before_starting_any_process(self):
        lab = SimpleNamespace(cmd=Mock(side_effect=["", "LISTEN 0 5 10.3.1.20:8081 0.0.0.0:*"]),
                              spawn=Mock())
        with self.assertRaisesRegex(RuntimeError, "b2 already has a listener"), services(lab):
            self.fail("fixture should reject an occupied port")
        self.assertEqual([call.args[0] for call in lab.cmd.call_args_list], ["a2", "b2"])
        lab.spawn.assert_not_called()


@unittest.skipUnless(os.name == "posix", "Linux namespace collector uses selectable pipes")
class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.processes = []
        self.listeners = []
        self.nodes = {name: SimpleNamespace(pid=100 + index)
                      for index, name in enumerate(("a1", "a2", "b1", "b2"))}
        self.nodes["a1"].popen = self.spawn_worker
        self.nodes["b1"].popen = self.spawn_research_worker
        self.attachments = [
            {"id": "a1", "tenant": "startup"},
            {"id": "a2", "tenant": "startup", "ipv4": "10.3.1.20", "ipv6": "fd00:4903:1::20"},
            {"id": "b2", "tenant": "research", "ipv4": "10.3.1.20", "ipv6": "fd00:4903:1::20"},
        ]
        self.lab = SimpleNamespace(temp=self.directory, nodes=self.nodes, spawn=self.spawn_listener,
                                   plan={"attachments": self.attachments})
        self.worker_code = """
import os, sys, time
from monitoring.live_probe import PROBES, Result, clock_sample, encode
for sequence, probe in enumerate(PROBES, 1):
    started = clock_sample()
    result = Result('timeout', connected=None if probe.port is None else False)
    os.write(1, encode(probe, result, sequence, *sys.argv[1:], started=started, completed=clock_sample()))
time.sleep(20)
"""
        self.research_worker_code = """
import os, sys, time
from monitoring.live_probe import Result, clock_sample
from monitoring.research_probe import encode
ids = sys.argv[1:]
for sequence, family in enumerate((4, 6), 1):
    started = clock_sample()
    result = Result('timeout', connected=False)
    os.write(1, encode(family, result, sequence, *ids, started, clock_sample()))
time.sleep(20)
"""

    def spawn_listener(self, name, argv, log):
        self.assertIn(name, ("a2", "b2"))
        self.assertEqual(argv[:4], [sys.executable, "-c", HTTP, name])
        self.listeners.append((name, argv[4], argv[5]))
        log.write_bytes(b"ready\n")
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
        self.processes.append(process)
        return process

    def spawn_worker(self, argv, **kwargs):
        self.assertEqual(argv[:4], [sys.executable, "-u", "-m", "monitoring.live_probe"])
        return subprocess.Popen([sys.executable, "-B", "-c", self.worker_code, *argv[4:]], **kwargs)

    def spawn_research_worker(self, argv, **kwargs):
        self.assertEqual(argv[:4], [sys.executable, "-u", "-m", "monitoring.research_probe"])
        return subprocess.Popen([sys.executable, "-B", "-c", self.research_worker_code, *argv[4:]], **kwargs)

    def read_status(self, monitor, wanted, reaped=False):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            report = json.loads(monitor.path.read_text())
            if report["status"] == wanted and (not reaped or
                    (report["worker_returncode"] is not None and None not in report["listener_returncodes"])):
                return report
            time.sleep(0.02)
        self.fail(f"expected {wanted}, got {report}")

    def test_startup_order_worker_failure_and_shutdown(self):
        with LiveMonitor(self.lab, LAB) as monitor:
            report = self.read_status(monitor, "running")
            self.assertEqual(len(report["observations"]), 6)
            self.assertEqual(report["lab_generation"], LAB)
            self.assertEqual(report["worker_generation"], monitor.worker_generation)
            self.assertEqual(len(set(self.listeners)), 8)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                research = json.loads(monitor.research.path.read_text())
                if research["status"] == "running":
                    break
                time.sleep(0.02)
            self.assertEqual(research["status"], "running")
            history = read_history(monitor.path, lab_generation=LAB, worker_generation=monitor.worker_generation)
            self.assertEqual(history.last_sequence, 6)
            research = json.loads(monitor.research.path.read_text())
            research_history, rows = validate_report(
                research, lab_generation=LAB, worker_generation=monitor.research.worker_generation)
            self.assertEqual(len(research_history), 2)
            self.assertEqual(set(rows), {"b1-b2-v4-tcp-8080", "b1-b2-v6-tcp-8080"})
            monitor.worker.terminate()
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertIn(failed["reason"], ("worker_exited", "pipe_closed"))
            self.assertEqual(failed["observations"], [])
            self.assert_invalid_history(monitor, failed)
            self.assertEqual(failed["worker_returncode"], -signal.SIGTERM)
            self.assert_reaped(monitor.worker)
            for process in self.processes:
                self.assert_reaped(process)

    def test_listener_failure_invalidates_snapshot(self):
        with LiveMonitor(self.lab, LAB) as monitor:
            self.read_status(monitor, "running")
            self.processes[0].terminate()
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual(failed["reason"], "listener_exited")
            self.assertEqual(failed["listener_returncodes"][0], -signal.SIGTERM)
            self.assert_invalid_history(monitor, failed)
            self.assert_reaped(self.processes[0])
            self.assert_reaped(monitor.worker)
            for process in self.processes:
                self.assert_reaped(process)

    def assert_reaped(self, process):
        self.assertIsNotNone(process.returncode)
        with self.assertRaises(ProcessLookupError):
            os.kill(process.pid, 0)

    def assert_invalid_history(self, monitor, report):
        self.assertEqual(report["history"]["entries"], [])
        self.assertFalse(report["history"]["valid"])
        with self.assertRaisesRegex(HistoryError, "unavailable"):
            read_history(monitor.path, lab_generation=LAB, worker_generation=monitor.worker_generation)

    def test_clean_shutdown_clears_snapshot_and_restart_has_new_generations(self):
        with LiveMonitor(self.lab, LAB) as first:
            self.read_status(first, "running")
        stopped = json.loads(first.path.read_text())
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["observations"], [])
        self.assertIsNone(stopped["reason"])
        self.assert_invalid_history(first, stopped)
        self.assert_reaped(first.worker)
        with LiveMonitor(self.lab, uuid4().hex) as second:
            report = self.read_status(second, "running")
            self.assertNotEqual(report["lab_generation"], stopped["lab_generation"])
            self.assertNotEqual(report["worker_generation"], stopped["worker_generation"])

    def test_closed_pipe_from_living_worker_is_detected(self):
        self.worker_code = "import os, time; os.close(1); time.sleep(20)"
        with LiveMonitor(self.lab, LAB) as monitor:
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual(failed["reason"], "pipe_closed")
            self.assertEqual(failed["worker_returncode"], -signal.SIGTERM)
            self.assert_reaped(monitor.worker)

    def test_eof_collects_workers_own_exit_status(self):
        self.worker_code = "import os, time, sys; os.close(1); time.sleep(.1); sys.exit(17)"
        with LiveMonitor(self.lab, LAB) as monitor:
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual(failed["reason"], "pipe_closed")
            self.assertEqual(failed["worker_returncode"], 17)
            self.assert_reaped(monitor.worker)

    def test_invalidates_before_wait_and_concurrent_close_leaves_stopped_status(self):
        waiting, allow_wait, closing = threading.Event(), threading.Event(), threading.Event()
        real_spawn = self.nodes["a1"].popen
        self.worker_code = "import os, time; os.close(1); time.sleep(20)"

        def spawn_worker(*args, **kwargs):
            process = real_spawn(*args, **kwargs)
            wait = process.wait

            def wait_after_invalidation(*args, **kwargs):
                waiting.set()
                if not allow_wait.wait(timeout=5):
                    raise RuntimeError("test did not release process wait")
                return wait(*args, **kwargs)

            process.wait = wait_after_invalidation
            return process

        self.nodes["a1"].popen = spawn_worker
        with LiveMonitor(self.lab, LAB) as monitor:
            errors = []

            def close():
                closing.set()
                try:
                    monitor.close()
                except Exception as error:
                    errors.append(error)

            closer = threading.Thread(target=close)
            try:
                self.assertTrue(waiting.wait(timeout=5))
                failed = self.read_status(monitor, "failed")
                self.assertEqual(failed["observations"], [])
                self.assertIsNone(failed["worker_returncode"])
                closer.start()
                self.assertTrue(closing.wait(timeout=5))
                self.assertTrue(monitor.stop.wait(timeout=5))
            finally:
                allow_wait.set()
                if closer.ident is not None:
                    closer.join(timeout=5)
            self.assertFalse(closer.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(self.read_status(monitor, "stopped", reaped=True)["observations"], [])

    def test_repeated_cleanup_leaves_unrelated_child_running(self):
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"]) as unrelated:
            try:
                with LiveMonitor(self.lab, LAB) as monitor:
                    self.read_status(monitor, "running")
                    with patch.object(monitor.worker, "terminate", wraps=monitor.worker.terminate) as terminate:
                        monitor.close()
                        monitor.close()
                        terminate.assert_called_once()
                    self.assertIsNone(unrelated.poll())
                    self.assert_reaped(monitor.worker)
            finally:
                unrelated.terminate()

    def test_malformed_pipe_invalidates_stream(self):
        self.worker_code = self.worker_code.replace(
            "time.sleep(20)", "os.write(1, b'untrusted-frame-content\\n'); time.sleep(20)"
        )
        log = io.StringIO()
        with patch("monitoring.live_monitor.sys.stderr", log), LiveMonitor(self.lab, LAB) as monitor:
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual(failed["reason"], "invalid_observation")
            self.assert_invalid_history(monitor, failed)
            monitor.collector.join(timeout=5)
        self.assertEqual(json.loads(log.getvalue()), {
            "event": "observation_rejected",
            "reason": "invalid observation encoding",
            "last_sequence": 6,
            "expected_sequence": 7,
            "expected_probe": PROBES[0].labels()["probe"],
            "worker_generation": monitor.worker_generation,
        })

    def test_pipe_backpressure_has_distinct_terminal_reason(self):
        self.worker_code = self.worker_code.replace("time.sleep(20)", "sys.exit(3)")
        with LiveMonitor(self.lab, LAB) as monitor:
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual(failed["reason"], "pipe_backpressure")
            self.assert_invalid_history(monitor, failed)

    def test_incomplete_frame_at_pipe_closure_invalidates_accepted_history(self):
        self.worker_code = self.worker_code.replace(
            "time.sleep(20)", "os.write(1, b'{'); os.close(1); time.sleep(20)"
        )
        with LiveMonitor(self.lab, LAB) as monitor:
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual((failed["last_sequence"], failed["reason"]), (6, "truncated_observation"))
            self.assert_invalid_history(monitor, failed)

    def test_collector_publication_error_invalidates_history(self):
        self.worker_code = self.worker_code.replace("time.sleep(20)", "time.sleep(.1)\n"
            "started = clock_sample()\nos.write(1, encode(PROBES[0], Result('timeout'), 7, "
            "*sys.argv[1:], started=started, completed=clock_sample()))\ntime.sleep(20)")
        monitor = LiveMonitor(self.lab, LAB)
        publish = monitor.publish

        def fail_on_update(status, reason=None):
            if status == "running" and monitor.stream.sequence == 7:
                raise OSError("simulated atomic publication error")
            publish(status, reason)

        with patch.object(monitor, "publish", side_effect=fail_on_update), monitor:
            failed = self.read_status(monitor, "failed", reaped=True)
            self.assertEqual(failed["reason"], "collector_error")
            self.assert_invalid_history(monitor, failed)

    def test_partial_listener_startup_cleans_up_without_launching_worker(self):
        normal_spawn = self.lab.spawn
        def fail_second(name, argv, log):
            if self.processes:
                raise OSError("listener launch failed")
            return normal_spawn(name, argv, log)
        self.lab.spawn = fail_second
        monitor = LiveMonitor(self.lab, LAB)
        with self.assertRaisesRegex(OSError, "listener launch failed"), monitor:
            self.fail("startup should fail")
        self.assertIsNone(monitor.worker)
        self.assertIsNotNone(self.processes[0].poll())

    def test_worker_launch_failure_cleans_up_all_listeners(self):
        with patch.object(self.nodes["a1"], "popen", side_effect=OSError("worker unavailable")):
            with self.assertRaisesRegex(OSError, "worker unavailable"), LiveMonitor(self.lab, LAB):
                self.fail("startup should fail")
        self.assertEqual(len(self.processes), 8)
        self.assertTrue(all(process.poll() is not None for process in self.processes))

    def test_shared_listener_binds_explicit_loopback_and_refuses_port_conflict(self):
        command = [sys.executable, "-c", HTTP, "a2", "0", "127.0.0.1"]
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            conflict = [*command[:4], str(occupied.getsockname()[1]), command[-1]]
            result = subprocess.run(conflict, capture_output=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"ready", result.stdout)
        with subprocess.Popen(command, stdout=subprocess.PIPE) as server:
            try:
                import select
                self.assertTrue(select.select([server.stdout], [], [], 3)[0])
                self.assertEqual(server.stdout.readline(), b"ready\n")
            finally:
                server.terminate()
                server.wait(timeout=3)
