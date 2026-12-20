import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from prometheus_client import CollectorRegistry, generate_latest

from monitoring.exporter import exporter
from monitoring.exporter.live import LiveCollector
from monitoring.live_history import HISTORY_CAPACITY, SCHEMA_VERSION, publish_snapshot
from monitoring.live_monitor import ObservationStream
from monitoring.live_probe import MAX_AGE_NS, PROBES, Result, clock_sample, encode
from monitoring.live_share import (
    READER_GID, RESEARCH_SESSION_FILE, RESEARCH_STATUS_FILE, SESSION_FILE, STATUS_FILE, snapshot_share,
)
from monitoring.research_history import RESEARCH_PROBES, SCHEMA_VERSION as RESEARCH_SCHEMA_VERSION
from monitoring.research_probe import encode as encode_research


def build_snapshot(ids, *, age=0, rounds=1, overrides=None):
    now = clock_sample()
    start = tuple(value - (rounds + age + 1) * 1_000_000_000 for value in now)
    stream = ObservationStream(ids["lab_generation"], ids["worker_generation"], start)
    for index in range(rounds):
        for slot, probe in enumerate(PROBES):
            ended = tuple(value + index * 1_000_000_000 + (slot + 1) * 10_000_000 for value in start)
            began = tuple(value - 500_000 for value in ended)
            if probe.port is None:
                default = Result("success", 1.25)
            elif probe.port == 8080:
                default = Result("success", identity="a2", connected=True)
            else:
                default = Result("timeout", connected=False)
            result = (overrides or {}).get((probe.family, probe.port), default)
            frame = encode(probe, result, stream.sequence + 1, **ids, started=began, completed=ended)
            # The ring can legitimately contain observations older than the pipe freshness limit.
            with patch("monitoring.live_probe.clock_sample", return_value=ended):
                stream.feed(frame)
    return {
        **ids, "schema_version": SCHEMA_VERSION, "status": "running", "reason": None,
        "worker_pid": 101, "listener_pids": list(range(102, 110)), "worker_returncode": None,
        "listener_returncodes": [None] * 8, "cleanup_failed": False,
        "namespace_pids": {"a1": 81, "a2": 82, "b1": 83, "b2": 84}, "last_sequence": stream.sequence,
        "expires_monotonic_ns": stream.expires_ns(), "observations": list(stream.latest.values()),
        "history": stream.history("running"),
    }


@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "use the root Linux snapshot fixture")
class LiveExporterTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(snapshot_share(self.directory))
        self.ids = {"lab_generation": uuid4().hex, "worker_generation": uuid4().hex}
        self.registry = CollectorRegistry()
        self.registry.register(LiveCollector(self.directory))

    def write(self, **options):
        report = build_snapshot(self.ids, **options)
        publish_snapshot(self.directory / SESSION_FILE, self.ids, shared_gid=READER_GID)
        self.publish(report)
        return report

    def publish(self, report):
        publish_snapshot(self.directory / STATUS_FILE, report, shared_gid=READER_GID)

    def write_research(self, *, overrides=None, age=0):
        worker = uuid4().hex
        ids = {"lab_generation": self.ids["lab_generation"], "worker_generation": worker}
        publish_snapshot(self.directory / RESEARCH_SESSION_FILE, ids, shared_gid=READER_GID)
        now = clock_sample()
        history = []
        for sequence, probe in enumerate(RESEARCH_PROBES, 1):
            completed = tuple(value - age * 1_000_000_000 - 1_000_000
                              + (sequence - 1) * 100_000 for value in now)
            started = (completed[0] - 100_000, completed[1] - 100_000)
            result = (overrides or {}).get(probe["family"], Result("success", identity="b2", connected=True))
            frame = encode_research(probe["family"], result, sequence, **ids,
                                    started=started, completed=completed)
            history.append(json.loads(frame))
        report = {
            "schema_version": RESEARCH_SCHEMA_VERSION, "status": "running", "reason": None,
            **ids, "worker_pid": 111, "worker_returncode": None, "last_sequence": len(history),
            "expires_monotonic_ns": min(row["completed_monotonic_ns"] for row in history) + MAX_AGE_NS,
            "history": history,
        }
        publish_snapshot(self.directory / RESEARCH_STATUS_FILE, report, shared_gid=READER_GID)
        return report

    def values(self, name, **labels):
        return [sample.value for family in self.registry.collect() for sample in family.samples
                if sample.name == name and all(sample.labels.get(k) == v for k, v in labels.items())]

    def test_fresh_values_units_and_expected_policy_denial(self):
        self.write()
        self.assertEqual(self.values("teras_probe_link_up"), [1, 1])
        self.assertEqual(self.values("teras_probe_rtt_milliseconds"), [1.25, 1.25])
        self.assertEqual(self.values("teras_live_service_up"), [1, 1])
        self.assertEqual(self.values("teras_live_policy_denial"), [1, 1])
        self.assertEqual(self.values("teras_probe_tcp_up", port="8081"), [0, 0])
        self.assertEqual(self.values("teras_live_endpoint_identity", port="8080"), [1, 1])
        self.assertEqual(self.values("teras_live_history_valid"), [1])
        self.assertEqual(self.values("teras_live_history_size"), [6])
        self.assertEqual(self.values("teras_live_history_capacity"), [HISTORY_CAPACITY])
        self.assertTrue(all(0 < value < MAX_AGE_NS / 1e9 for value in self.values("teras_live_observation_age_seconds")))
        self.assertEqual(self.values("teras_probe_packet_loss_ratio"), [])

    def test_policy_violation_wrong_identity_and_infrastructure_are_distinct(self):
        self.write(overrides={
            (4, 8081): Result("success", identity="a2", connected=True),
            (6, 8080): Result("unexpected_identity", identity="b2", connected=True),
            (4, 8080): Result("infrastructure_failure", connected=False),
        })
        self.assertEqual(self.values("teras_live_policy_denial"), [0, 1])
        self.assertEqual(self.values("teras_live_endpoint_identity", port="8080"), [-1, 0])
        self.assertEqual(self.values("teras_live_service_up"), [-1, -1])
        self.assertEqual(self.values("teras_probe_tcp_up", port="8080"), [-1, 1])

    def test_expired_absent_malformed_and_inconsistent_data_do_not_retain_success(self):
        self.assertEqual(self.values("teras_live_collector_up"), [0])
        self.write(age=25)
        self.assertEqual(self.values("teras_live_history_valid"), [-1])
        self.assertEqual(self.values("teras_probe_link_up"), [-1, -1])
        self.assertEqual(self.values("teras_probe_result_stale"), [1] * 6)
        self.assertTrue(all(value != value for value in self.values("teras_probe_rtt_milliseconds")))
        report = self.write()
        report["history"]["entries"].pop()
        self.publish(report)
        self.assertEqual(self.values("teras_live_history_valid"), [0])
        (self.directory / STATUS_FILE).write_text("{")
        self.assertEqual(self.values("teras_live_service_up"), [-1, -1])
        self.assertEqual(self.values("teras_live_history_valid"), [0])

    def test_terminal_worker_listener_and_stream_failures(self):
        for reason, worker, listeners, validity in (
            ("worker_exited", 0, None, -1), ("listener_exited", None, -15, -1),
            ("pipe_backpressure", 3, -15, 0),
        ):
            report = self.write()
            report.update(status="failed", reason=reason, worker_returncode=worker,
                          listener_returncodes=[listeners] + [None] * 7,
                          expires_monotonic_ns=None, observations=[])
            report["history"].update(valid=False, entries=[])
            self.publish(report)
            self.assertEqual(self.values("teras_live_worker_up"), [0 if worker is not None else -1])
            self.assertEqual(self.values("teras_live_listeners_up"), [0 if listeners is not None else -1])
            self.assertEqual(self.values("teras_live_history_valid"), [validity])
            self.assertEqual(self.values("teras_live_service_up"), [-1, -1])

    def test_atomic_replacement_requires_current_session_and_keeps_labels_bounded(self):
        self.write()
        path = self.directory / STATUS_FILE
        first = path.stat()
        with path.open() as previous:
            self.ids["worker_generation"] = uuid4().hex
            self.publish(build_snapshot(self.ids, overrides={(4, 8080): Result("failed", connected=False)}))
            self.assertNotEqual(path.stat().st_ino, first.st_ino)
            self.assertNotEqual(json.load(previous)["worker_generation"], self.ids["worker_generation"])
        self.assertEqual(self.values("teras_live_history_valid"), [-1])
        self.write(overrides={(4, 8080): Result("failed", connected=False)})
        self.assertEqual(self.values("teras_live_service_up"), [0, 1])
        metrics = generate_latest(self.registry).decode()
        self.assertNotIn("simulated", metrics)
        self.assertNotIn(self.ids["worker_generation"], metrics)
        self.assertNotIn("sequence=", metrics)
        self.assertTrue(all(len(family.samples) <= 6 for family in self.registry.collect()))
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(path.stat().st_gid, READER_GID)

    def test_eviction_and_process_permissions(self):
        self.write(rounds=17)
        self.assertEqual(self.values("teras_live_history_valid"), [1])
        self.assertEqual(self.values("teras_live_history_evicted"), [6])
        self.assertEqual(self.values("teras_live_history_size"), [96])
        (self.directory / STATUS_FILE).chmod(0o644)
        self.assertEqual(self.values("teras_live_history_valid"), [0])

    def test_research_identity_health_and_tcp_diagnostic_are_tenant_scoped(self):
        self.write()
        self.write_research(overrides={4: Result("timeout", connected=False)})
        self.assertEqual(self.values("teras_research_service_health"), [0])
        self.assertEqual(self.values("teras_research_service_up", family="ipv4"), [0])
        self.assertEqual(self.values("teras_research_service_up", family="ipv6"), [1])
        self.assertEqual(self.values("teras_research_tcp_up", family="ipv4"), [0])
        self.assertEqual(self.values("teras_research_endpoint_identity", family="ipv6"), [1])
        self.assertEqual(self.values("teras_research_collector_up"), [1])

    def test_research_stale_missing_or_wrong_identity_is_unknown_or_down(self):
        self.write()
        self.write_research(age=25)
        self.assertEqual(self.values("teras_research_service_health"), [-1])
        self.assertEqual(self.values("teras_research_service_up"), [-1, -1])
        self.assertEqual(self.values("teras_research_observation_stale"), [1, 1])
        self.write_research(overrides={6: Result("unexpected_identity", connected=True)})
        self.assertEqual(self.values("teras_research_service_health"), [0])
        self.assertEqual(self.values("teras_research_endpoint_identity", family="ipv6"), [0])
        (self.directory / RESEARCH_STATUS_FILE).unlink()
        self.assertEqual(self.values("teras_research_service_health"), [-1])
        self.assertEqual(self.values("teras_research_observation_stale"), [1, 1])

    def test_share_refuses_other_writer_and_clears_session_on_close(self):
        self.write()
        with self.assertRaises(BlockingIOError), snapshot_share(self.directory):
            self.fail("a second writer entered the share")
        self.assertTrue((self.directory / SESSION_FILE).is_file())
        other = self.directory / "empty"
        other.mkdir()
        with snapshot_share(other):
            publish_snapshot(other / SESSION_FILE, self.ids, shared_gid=READER_GID)
        self.assertFalse((other / SESSION_FILE).exists())


class ExporterCliTests(unittest.TestCase):
    def test_live_mode_does_not_load_probe_configuration(self):
        with (patch("sys.argv", ["exporter", "--live-directory", "/nonexistent"]),
              patch("monitoring.exporter.exporter.load_config") as load,
              patch("monitoring.exporter.exporter.start_http_server") as serve,
              patch("monitoring.exporter.exporter.signal.signal"),
              patch("monitoring.exporter.exporter.threading.Event") as event):
            event.return_value.wait.return_value = None
            serve.return_value = Mock(), None
            exporter.main()
        load.assert_not_called()
