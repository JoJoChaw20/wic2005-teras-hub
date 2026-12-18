import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from monitoring.live_history import (
    HISTORY_CAPACITY, MAX_SNAPSHOT_BYTES, SCHEMA_VERSION, HistoryError,
    publish_snapshot, read_history, tcp_history,
)
from monitoring.live_monitor import ObservationStream
from monitoring.live_probe import PROBES, Result, encode, main
from recovery.safeguards import FailureStreak, Settings, failure_tail


NS = 1_000_000_000
BASE_WALL = 1_790_000_000 * NS
BASE_MONO = 1000 * NS
LAB = uuid4().hex
WORKER = uuid4().hex


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / "status.json"
        self.stream = ObservationStream(LAB, WORKER, (BASE_MONO, BASE_WALL))
        self.now = BASE_MONO, BASE_WALL
        self.settings = Settings()

    def clocks(self, elapsed_ns):
        return BASE_MONO + elapsed_ns, BASE_WALL + elapsed_ns

    def emit(self, result, *, period_ns=3 * NS, spacing_ns=100_000_000, edits=None):
        index = self.stream.sequence
        probe = PROBES[index % len(PROBES)]
        offset = (index // len(PROBES)) * period_ns + (index % len(PROBES) + 1) * spacing_ns
        started = self.clocks(offset)
        completed = self.clocks(offset + spacing_ns // 2)
        frame = encode(probe, result, index + 1, LAB, WORKER, started=started, completed=completed)
        if edits:
            row = json.loads(frame)
            row.update(edits)
            frame = json.dumps(row).encode("ascii") + b"\n"
        self.now = completed
        with patch("monitoring.live_probe.clock_sample", return_value=self.now):
            self.stream.feed(frame)

    def cycle(self, outcome="failed", **timing):
        connected = True if outcome == "success" else False
        ipv4 = Result(outcome, identity="a2" if connected else None, connected=connected)
        for probe in PROBES:
            result = Result("success", 1.0) if probe.port is None else Result("timeout", connected=False)
            self.emit(ipv4 if probe.family == 4 and probe.port == 8080 else result, **timing)

    def report(self):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "running",
            "reason": None,
            "worker_pid": 101,
            "listener_pids": list(range(102, 110)),
            "worker_returncode": None,
            "listener_returncodes": [None] * 8,
            "namespace_pids": {"a1": 81, "a2": 82, "b1": 83, "b2": 84},
            "cleanup_failed": False,
            "lab_generation": LAB,
            "worker_generation": WORKER,
            "observations": list(self.stream.latest.values()),
            "last_sequence": self.stream.sequence,
            "expires_monotonic_ns": self.stream.expires_ns(),
            "history": self.stream.history("running"),
        }

    def read(self, report=None, **options):
        publish_snapshot(self.path, self.report() if report is None else report)
        return self.load(**options)

    def load(self, **options):
        expected = {"lab_generation": LAB, "worker_generation": WORKER}
        with patch("monitoring.live_history.clock_sample", return_value=self.now):
            return read_history(self.path, **(expected | options))

    def project(self, snapshot):
        with patch("monitoring.live_history.clock_sample", return_value=self.now):
            return tcp_history(snapshot, self.settings)

    def tail(self, series):
        data = SimpleNamespace(tcp_history=series, tcp_at=series[-1].at, tcp_up=series[-1].status)
        return failure_tail(data, self.now[1] / NS, self.settings)

    def test_global_and_per_probe_sequences_and_measured_duration(self):
        for _ in range(3):
            self.cycle()
        snapshot = self.read(after_sequence=6)
        self.assertEqual((snapshot.first_sequence, snapshot.last_sequence), (1, 18))
        self.assertEqual([row["sequence"] for row in snapshot.entries], list(range(1, 19)))
        ip4_tcp = [row for row in snapshot.entries if row["probe"] == "a1-a2-v4-tcp-8080"]
        self.assertEqual([row["sequence"] for row in ip4_tcp], [2, 8, 14])
        self.assertEqual([row["probe_sequence"] for row in ip4_tcp], [1, 2, 3])
        self.assertTrue(all(row["duration_ns"] == 50_000_000 for row in snapshot.entries))
        self.assertEqual([row["sequence"] for row in snapshot.observations], list(range(13, 19)))

    def test_worker_sizes_and_measures_one_attempt_independently_of_the_round(self):
        with (patch("monitoring.live_probe.signal.signal"),
              patch("monitoring.live_probe.sys.stdout.fileno", return_value=4),
              patch("monitoring.live_probe.os.set_blocking"),
              patch("monitoring.live_probe.clock_sample", side_effect=[self.clocks(10), self.clocks(70)]),
              patch("monitoring.live_probe.observe_icmp", return_value=Result("success", 0.0)),
              patch("monitoring.live_probe.os.write", side_effect=BrokenPipeError) as write):
            self.assertEqual(main(LAB, WORKER), 2)
        result = json.loads(write.call_args.args[1])
        self.assertEqual(result["started_monotonic_ns"], BASE_MONO + 10)
        self.assertEqual(result["completed_unix_ns"], BASE_WALL + 70)
        self.assertEqual(result["duration_ns"], 60)

    def test_overlap_keeps_original_denial_times_and_completion_watermark(self):
        for probe in PROBES[:-1]:
            result = Result("success", 1.0) if probe.port is None else Result("timeout", connected=False)
            self.emit(result)
        high_water_mark = self.stream.previous
        start, end = self.clocks(270_000_000), self.clocks(420_000_000)
        with patch("monitoring.live_probe.clock_sample", return_value=self.now):
            self.stream.feed(encode(PROBES[-1], Result("timeout", connected=False), 6,
                                    LAB, WORKER, started=start, completed=end))
        self.assertEqual(self.stream.previous, high_water_mark)
        row = self.read().observations[-1]
        self.assertEqual(row["started_monotonic_ns"], start[0])
        self.assertEqual(row["completed_monotonic_ns"], end[0])

    def test_three_distinct_fresh_failures_use_unchanged_recovery_contract(self):
        streak = FailureStreak()
        observed = []
        for _ in range(3):
            self.cycle()
            series = self.project(self.read())
            tail = self.tail(series)
            observed.append(streak.observe(tail, series[-1], LAB, self.now[1] / NS, self.settings))
        self.assertEqual(observed, [False, False, True])
        streak.observe(tail, series[-1], LAB, self.now[1] / NS, self.settings)
        self.assertEqual(len(streak.counted), 3)

    def test_slow_reader_cannot_miss_success_between_failures(self):
        snapshots = []
        for outcome in ("failed", "failed", "success", "failed", "failed"):
            self.cycle(outcome)
            if outcome == "failed":
                snapshots.append(self.project(self.read())[-1])
        series = self.project(self.read())
        self.assertEqual([entry.status for entry in snapshots], [0, 0, 0, 0])
        self.assertEqual([entry.status for entry in series], [0, 0, 1, 0, 0])
        self.assertEqual([entry.sequence for entry in self.tail(series)], [4, 5])

    def test_unknown_infrastructure_and_connected_timeouts_break_failure_tail(self):
        for outcome in ("failed", "failed", "unknown", "infrastructure_failure"):
            self.cycle(outcome)
        for probe in PROBES:
            self.emit(Result("timeout", connected=None if probe.port is None else True))
        self.cycle()
        series = self.project(self.read())
        self.assertEqual([entry.status for entry in series], [0, 0, -1, -1, -1, 0])
        self.assertEqual(len(self.tail(series)), 1)

    def test_missing_duplicate_out_of_order_and_coherence_fail_closed(self):
        for _ in range(3):
            self.cycle()
        for indices in ([0, 2], [0, 0, 2], [1, 0, 2]):
            report = self.report()
            entries = report["history"]["entries"]
            entries[:3] = [entries[i] for i in indices]
            with self.assertRaises(HistoryError):
                self.read(report)
        report = self.report()
        report["observations"][1] = dict(report["observations"][1], outcome="unknown")
        with self.assertRaisesRegex(HistoryError, "disagree"):
            self.read(report)

    def test_bounded_retention_and_reader_cursor(self):
        for _ in range(HISTORY_CAPACITY // len(PROBES) + 2):
            self.cycle()
        snapshot = self.read(after_sequence=12)
        self.assertEqual((snapshot.first_sequence, snapshot.last_sequence), (13, 108))
        self.assertEqual(snapshot.evicted_through_sequence, 12)
        self.assertEqual(len(snapshot.entries), HISTORY_CAPACITY)
        self.assertEqual(len(self.tail(self.project(snapshot))), 5)
        with self.assertRaisesRegex(HistoryError, "lagged"):
            self.load(after_sequence=11)

    def test_retention_cannot_hide_a_gap_in_the_fresh_window(self):
        for _ in range(HISTORY_CAPACITY // len(PROBES) + 1):
            self.cycle(period_ns=NS // 10, spacing_ns=NS // 100)
        snapshot = self.read()
        with self.assertRaisesRegex(HistoryError, "complete freshness window"):
            self.project(snapshot)
        report = self.report()
        report["history"]["entries"].pop(0)
        with self.assertRaisesRegex(HistoryError, "retained sequence range"):
            self.read(report)

    def test_stale_terminal_and_inaccessible_data_fail_closed(self):
        self.cycle()
        snapshot = self.read()
        self.now = self.clocks(16 * NS)
        with self.assertRaisesRegex(HistoryError, "TCP observation is stale"):
            self.project(snapshot)
        self.now = self.clocks(21 * NS)
        with self.assertRaisesRegex(HistoryError, "expired"):
            self.load()
        report = self.report()
        report["status"] = "failed"
        with self.assertRaisesRegex(HistoryError, "unavailable"):
            self.read(report)
        report = self.report()
        del report["reason"]
        with self.assertRaisesRegex(HistoryError, "schema"):
            self.read(report)
        self.path.unlink()
        with self.assertRaisesRegex(HistoryError, "unavailable"):
            self.load()

    def test_generation_rollover_requires_current_ids_and_history_starts_at_one(self):
        self.cycle()
        for options in ({"lab_generation": uuid4().hex}, {"worker_generation": uuid4().hex}):
            with self.assertRaisesRegex(HistoryError, "generation changed"):
                self.read(**options)
        report = self.report()
        report["history"]["entries"][2] = dict(report["history"]["entries"][2], worker_generation=uuid4().hex)
        with self.assertRaisesRegex(HistoryError, "invalid observation stream"):
            self.read(report)
        self.stream = ObservationStream(LAB, WORKER, self.clocks(0))
        result = Result("failed", connected=False)
        later_frame = encode(PROBES[1], result, 2, LAB, WORKER,
                             started=self.clocks(1), completed=self.clocks(100))
        with self.assertRaisesRegex(ValueError, "invalid observation stream"):
            self.stream.feed(later_frame)

    def test_invalid_timing_rejects_duration_future_and_clock_steps(self):
        for edit in ({"duration_ns": True}, {"probe_sequence": 2}, {"started_monotonic_ns": BASE_MONO - 1},
                     {"completed_unix_ns": BASE_WALL + NS}, {"started_unix_ns": BASE_WALL - NS}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.emit(Result("unknown"), edits=edit)
        self.cycle()
        self.read()
        self.now = (self.now[0] + NS, self.now[1] + 2 * NS)
        with self.assertRaisesRegex(HistoryError, "timestamp"):
            self.load()

    def test_private_atomic_publication_and_rejects_overlong_or_malformed_snapshot(self):
        self.cycle()
        self.read()
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.path.chmod(0o644)
            with self.assertRaisesRegex(HistoryError, "private regular file"):
                self.load()
            self.path.chmod(0o600)
            other = self.directory / "real-status.json"
            self.path.rename(other)
            self.path.symlink_to(other)
            with self.assertRaisesRegex(HistoryError, "unavailable"):
                self.load()
            self.path.unlink()
            other.rename(self.path)
        for content in (b'{"schema_version":2,"schema_version":2}', b'{"status":', b"x" * (MAX_SNAPSHOT_BYTES + 1)):
            self.path.write_bytes(content)
            with self.assertRaises(HistoryError):
                self.load()
