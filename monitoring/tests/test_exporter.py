import math
import socket
import subprocess
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import yaml
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.parser import text_string_to_metric_families

from exporter import Config, IcmpResult, Monitor, Target, load_config, probe_icmp, probe_tcp


class ConfigTests(unittest.TestCase):
    default_path = Path(__file__).resolve().parents[1] / "config" / "targets.yml"

    def load_text(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "targets.yml"
            path.write_text(text, encoding="utf-8")
            return load_config(path)

    def config_text(self):
        return self.default_path.read_text(encoding="utf-8")

    def test_default_config_is_a_simulated_tcp_8080_probe(self):
        config = load_config(self.default_path)
        self.assertEqual(config.environment, "simulated")
        self.assertEqual(config.targets[0].tcp_port, 8080)

    def test_rejects_unknown_top_level_and_target_keys(self):
        for key in ("tcp_port", "interval_seconds"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, f"unknown key '{key}_typo'"):
                self.load_text(self.config_text().replace(f"{key}:", f"{key}_typo:"))

    def test_rejects_missing_file_and_malformed_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                load_config(Path(directory) / "missing.yml")
        with self.assertRaises(yaml.YAMLError):
            self.load_text("targets: [")
        with self.assertRaisesRegex(ValueError, "configuration must be a mapping"):
            self.load_text("- demo-target")

    def test_rejects_missing_required_fields(self):
        for key in ("source", "interval_seconds", "address", "tenant"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                config = "\n".join(line for line in self.config_text().splitlines()
                                   if not line.lstrip().startswith(f"{key}:"))
                self.load_text(config)

    def test_rejects_invalid_addresses_and_ports(self):
        for address in ("192.0.2.256", "2001:::1", "demo..target", "-demo"):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, "invalid IP address or hostname"):
                self.load_text(self.config_text().replace("address: demo-target", f'address: "{address}"'))
        for port in ("0", "65536", "true", '"8080"', "null"):
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, "tcp_port"):
                self.load_text(self.config_text().replace("tcp_port: 8080", f"tcp_port: {port}"))

    def test_rejects_invalid_intervals(self):
        for key, entry, bad in (
            ("interval_seconds", "5", "0"),
            ("timeout_seconds", "1", ".inf"),
            ("stale_after_seconds", "30", "5"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                self.load_text(self.config_text().replace(f"{key}: {entry}", f"{key}: {bad}"))

    def test_accepts_icmp_only_and_tcp_targets_with_numeric_addresses(self):
        config = self.load_text(self.config_text().replace("address: demo-target", "address: 192.0.2.1") + """
  - name: demo-v6
    tenant: simulated-research
    address: "2001:db8::1"
""")
        self.assertEqual(config.targets, (
            Target("demo-a2", "simulated-startup", "192.0.2.1", 8080),
            Target("demo-v6", "simulated-research", "2001:db8::1", None),
        ))


class IcmpTests(unittest.TestCase):
    def test_partial_loss_and_average_rtt_come_from_batch_summary(self):
        output = (
            "3 packets transmitted, 2 received, 33.3333% packet loss, time 2020ms\n"
            "rtt min/avg/max/mdev = 0.123/1.250/2.377/0.100 ms\n"
        )
        with patch("exporter.subprocess.run", return_value=subprocess.CompletedProcess([], 0, output, "")) as run:
            result = probe_icmp("2001:db8::1", count=3, timeout=1)
        self.assertEqual(result, IcmpResult(1, 1 / 3, 1.25))
        self.assertTrue(run.call_args.kwargs["timeout"] > 0)
        self.assertEqual(run.call_args.kwargs["env"]["LC_ALL"], "C")

    def test_no_echo_replies_means_down_with_full_loss(self):
        output = "3 packets transmitted, 0 received, +3 errors, 100% packet loss, time 2020ms\n"
        with patch("exporter.subprocess.run", return_value=subprocess.CompletedProcess([], 1, output, "")):
            result = probe_icmp("192.0.2.1", count=3, timeout=1)
        self.assertEqual(result.reachable, 0)
        self.assertEqual(result.loss_ratio, 1)
        self.assertTrue(math.isnan(result.rtt_milliseconds))

    def test_unavailable_probe_is_distinct_from_full_loss(self):
        failures = [
            FileNotFoundError("ping"),
            subprocess.TimeoutExpired("ping", 1),
            subprocess.CompletedProcess([], 2, "", "permission denied"),
            subprocess.CompletedProcess([], 1, "1 packets transmitted, 0 received", ""),
            subprocess.CompletedProcess([], 0, "unexpected output", ""),
        ]
        for failure in failures:
            with self.subTest(failure=failure):
                with patch("exporter.subprocess.run", side_effect=[failure]), self.assertLogs("exporter", "WARNING"):
                    result = probe_icmp("192.0.2.1", count=3, timeout=1)
                self.assertEqual(result.reachable, -1)
                self.assertTrue(math.isnan(result.loss_ratio))


class TcpTests(unittest.TestCase):
    def test_tcp_availability_with_a_local_listening_socket(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", 0))
            address, port = server.getsockname()
            self.assertEqual(probe_tcp(address, port, timeout=1), 0)
            server.listen()
            self.assertEqual(probe_tcp(address, port, timeout=1), 1)

    def test_tcp_timeout_and_resolution_error(self):
        with patch("exporter.socket.socket") as factory:
            factory.return_value.__enter__.return_value.connect.side_effect = TimeoutError
            self.assertEqual(probe_tcp("192.0.2.1", 8080, timeout=1), 0)
        with (
            patch("exporter.socket.getaddrinfo", side_effect=socket.gaierror),
            patch("exporter.subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "")),
            self.assertLogs("exporter", "WARNING"),
        ):
            self.assertEqual(probe_tcp("test.invalid", 8080, timeout=1), -1)

    def test_dns_resolution_timeout_uses_remaining_budget(self):
        with (
            patch("exporter.socket.getaddrinfo", side_effect=socket.gaierror),
            patch("exporter.time.monotonic", side_effect=[10, 10.25]),
            patch("exporter.subprocess.run", side_effect=subprocess.TimeoutExpired("resolver", 0.75)) as resolver,
            patch("exporter.socket.socket") as connection,
            self.assertLogs("exporter", "WARNING"),
        ):
            self.assertEqual(probe_tcp("test.invalid", 8080, timeout=1), -1)
        self.assertEqual(resolver.call_args.kwargs["timeout"], 0.75)
        connection.assert_not_called()

    def test_tcp_attempts_share_the_budget_left_after_resolution(self):
        candidates = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (f"192.0.2.{i}", 8080))
            for i in (1, 2, 3)
        ]
        with (
            patch("exporter.resolve_tcp_addresses", return_value=candidates) as resolve,
            patch("exporter.time.monotonic", side_effect=[10, 10.25, 10.75, 11]),
            patch("exporter.socket.socket") as factory,
        ):
            connection = factory.return_value.__enter__.return_value
            connection.connect.side_effect = [ConnectionRefusedError, TimeoutError]
            self.assertEqual(probe_tcp("test.invalid", 8080, timeout=1), 0)
        resolve.assert_called_once_with("test.invalid", 8080, 11)
        self.assertEqual([call.args[0] for call in connection.settimeout.call_args_list], [0.75, 0.25])
        self.assertEqual(connection.connect.call_count, 2)


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.target = Target("demo-a2", "simulated-startup", "demo-target", 8080)
        config = Config("simulated", "demo-exporter", 5, 30, 1, 3, (self.target,))
        self.monitor = Monitor(config)
        self.registry = CollectorRegistry()
        self.registry.register(self.monitor)

    def samples(self, target=None, probe=None):
        exposition = generate_latest(self.registry).decode()
        return {
            sample.name: sample
            for family in text_string_to_metric_families(exposition)
            for sample in family.samples
            if sample.labels.get("target") == (target or self.target.name) and sample.labels.get("probe") == probe
        }

    def test_metrics_include_context_timestamp_and_tcp_result(self):
        with (
            patch("exporter.probe_icmp", return_value=IcmpResult(1, 1 / 3, 4.2)),
            patch("exporter.probe_tcp", return_value=0) as tcp_probe,
            patch("exporter.time.time", return_value=1_700_000_000),
        ):
            self.monitor.poll_icmp(self.target)
            self.monitor.poll_tcp(self.target)
        tcp_probe.assert_called_once_with("demo-target", 8080, 1)
        samples = self.samples()
        self.assertEqual(samples["teras_probe_rtt_milliseconds"].value, 4.2)
        self.assertEqual(samples["teras_probe_packet_loss_ratio"].value, 1 / 3)
        self.assertEqual(samples["teras_probe_link_up"].value, 1)
        self.assertEqual(samples["teras_probe_tcp_up"].value, 0)
        self.assertEqual(samples["teras_probe_stale"].value, 0)
        self.assertEqual(samples["teras_probe_completed_timestamp_seconds"].value, 1_700_000_000)
        self.assertEqual(samples["teras_probe_tcp_up"].labels, {
            "environment": "simulated", "source": "demo-exporter", "tenant": "simulated-startup",
            "target": "demo-a2", "address": "demo-target", "port": "8080",
        })

    def test_waiting_and_stale_samples_are_unknown_and_keep_last_timestamp(self):
        waiting = self.samples()
        self.assertEqual(waiting["teras_probe_stale"].value, 1)
        self.assertEqual(waiting["teras_probe_link_up"].value, -1)
        self.assertTrue(math.isnan(waiting["teras_probe_completed_timestamp_seconds"].value))
        with (
            patch("exporter.probe_icmp", return_value=IcmpResult(1, 0, 0.1)),
            patch("exporter.probe_tcp", return_value=1),
            patch("exporter.time.monotonic", return_value=100),
            patch("exporter.time.time", return_value=1_700_000_000),
        ):
            self.monitor.poll_icmp(self.target)
            self.monitor.poll_tcp(self.target)
        with patch("exporter.time.monotonic", return_value=130):
            stale = self.samples()
        self.assertEqual(stale["teras_probe_stale"].value, 1)
        self.assertEqual(stale["teras_probe_link_up"].value, -1)
        self.assertEqual(stale["teras_probe_tcp_up"].value, -1)
        self.assertTrue(math.isnan(stale["teras_probe_packet_loss_ratio"].value))
        self.assertTrue(math.isnan(stale["teras_probe_rtt_milliseconds"].value))
        self.assertEqual(stale["teras_probe_completed_timestamp_seconds"].value, 1_700_000_000)

    def test_slow_tcp_neither_blocks_icmp_updates_nor_refreshes_expired_icmp(self):
        tcp_started = threading.Event()
        release_tcp = threading.Event()
        now = 0

        def slow_tcp(*args):
            tcp_started.set()
            release_tcp.wait(5)
            return 1

        worker = threading.Thread(target=self.monitor.poll_tcp, args=(self.target,))
        with (
            patch("exporter.probe_icmp", return_value=IcmpResult(1, 0, 4.2)),
            patch("exporter.probe_tcp", side_effect=slow_tcp),
            patch("exporter.time.monotonic", side_effect=lambda: now),
            patch("exporter.time.time", side_effect=lambda: 1_700_000_000 + now),
        ):
            worker.start()
            try:
                self.assertTrue(tcp_started.wait(5))
                for now in (3, 10):
                    self.monitor.poll_icmp(self.target)
                    self.assertEqual(self.samples()["teras_probe_link_up"].value, 1)
                    self.assertEqual(self.samples()["teras_probe_tcp_up"].value, -1)
                    icmp = self.samples(probe="icmp")
                    self.assertEqual(icmp["teras_probe_result_timestamp_seconds"].value, 1_700_000_000 + now)
                    self.assertEqual(icmp["teras_probe_result_stale"].value, 0)
                self.assertTrue(math.isnan(self.samples(probe="tcp")["teras_probe_result_timestamp_seconds"].value))
                now = 40
            finally:
                release_tcp.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            expired = self.samples()
            self.assertEqual(expired["teras_probe_link_up"].value, -1)
            self.assertEqual(expired["teras_probe_tcp_up"].value, 1)
            self.assertEqual(expired["teras_probe_stale"].value, 1)
            self.assertEqual(expired["teras_probe_completed_timestamp_seconds"].value, 1_700_000_010)
            self.assertEqual(self.samples(probe="icmp")["teras_probe_result_stale"].value, 1)
            tcp = self.samples(probe="tcp")
            self.assertEqual(tcp["teras_probe_result_stale"].value, 0)
            self.assertEqual(tcp["teras_probe_result_timestamp_seconds"].value, 1_700_000_040)
            now = 70
            self.monitor.poll_icmp(self.target)
            self.assertEqual(self.samples()["teras_probe_link_up"].value, 1)
            self.assertEqual(self.samples()["teras_probe_tcp_up"].value, -1)

    def test_multiple_targets_keep_independent_results_and_labels(self):
        other = Target("demo-b2", "simulated-research", self.target.address, None)
        self.monitor = Monitor(replace(self.monitor.config, targets=(self.target, other)))
        self.registry = CollectorRegistry()
        self.registry.register(self.monitor)
        with patch("exporter.probe_icmp", side_effect=[IcmpResult(1, 0, 4.2), IcmpResult(0, 1)]):
            self.monitor.poll_icmp(self.target)
            self.monitor.poll_icmp(other)
        with patch("exporter.probe_tcp", return_value=1):
            self.monitor.poll_tcp(self.target)
        first = self.samples()
        second = self.samples(target=other.name)
        self.assertEqual(first["teras_probe_link_up"].value, 1)
        self.assertEqual(first["teras_probe_tcp_up"].value, 1)
        self.assertEqual(second["teras_probe_link_up"].value, 0)
        self.assertEqual(second["teras_probe_packet_loss_ratio"].value, 1)
        self.assertEqual(second["teras_probe_link_up"].labels["tenant"], other.tenant)
        self.assertEqual(second["teras_probe_stale"].value, 0)
        self.assertNotIn("teras_probe_tcp_up", second)
        self.assertFalse(self.samples(target=other.name, probe="tcp"))


if __name__ == "__main__":
    unittest.main()
