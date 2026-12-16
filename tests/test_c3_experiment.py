"""Measurement-input contracts independent of live kernel capabilities."""
import copy
import pathlib
import unittest
import tempfile
import json
from unittest.mock import Mock, patch
import yaml

from comparison.experiment import endpoint_macs, ping_summary
from comparison.probes import measurements


class ExperimentTests(unittest.TestCase):
    def test_mac_assignment_is_order_independent_unique_and_local(self):
        intent = yaml.safe_load((pathlib.Path(__file__).resolve().parents[1] /
                                 'intent/teras-hub.yaml').read_text())
        reordered = copy.deepcopy(intent)
        reordered['attachments'].reverse()
        actual = endpoint_macs(intent)
        self.assertEqual(actual, endpoint_macs(reordered))
        self.assertEqual(len(set(actual.values())), 7)
        self.assertTrue(all(int(mac[:2], 16) & 3 == 2 for mac in actual.values()))

    def test_ping_retains_latency_and_loss(self):
        text = ('10 packets transmitted, 9 received, 10% packet loss, time 1800ms\n'
                'rtt min/avg/max/mdev = 0.100/0.250/0.500/0.010 ms\n')
        actual = ping_summary(text)
        self.assertEqual(actual['packet_loss_percent'], 10)
        self.assertEqual(actual['received'], 9)
        self.assertEqual(actual['rtt_mean_ms'], .25)

    def test_incomplete_metrics_are_not_silently_treated_as_zero(self):
        with self.assertRaises(ValueError):
            ping_summary('10 packets transmitted, 0 received, 100% packet loss')

    def scheduled_run(self, cost, output):
        clock = [100.0]
        lab = Mock()
        lab.plan = {'attachments': [{'id': 'a2', 'ipv4': '10.3.1.20',
                                     'ipv6': 'fd00:4903:1::20'}]}
        def command(*args):
            clock[0] += cost
            return 'a2\n0.005'
        lab.cmd.side_effect = command
        text = ('2 packets transmitted, 2 received, 0% packet loss\n'
                'rtt min/avg/max/mdev = 0.1/0.2/0.3/0.01 ms')
        with patch('comparison.probes.ready'), patch('comparison.probes.ping', return_value=(True, text)), \
             patch('comparison.probes.time.monotonic', side_effect=lambda: clock[0]), \
             patch('comparison.probes.time.sleep', side_effect=lambda duration: clock.__setitem__(0, clock[0]+duration)):
            return measurements(lab, 2, warmup=3, interval=.25, output=output)

    def test_request_windows_and_source_ports_are_repeatable(self):
        first = self.scheduled_run(.01, None)
        second = self.scheduled_run(.02, None)
        self.assertTrue(first['passed'] and second['passed'])
        self.assertEqual(first['request_window_seconds_per_family'], .5)
        for family in ('4', '6'):
            for field in ('source_port', 'scheduled_offset_seconds'):
                self.assertEqual([r[field] for r in first['http_samples'][family]],
                                 [r[field] for r in second['http_samples'][family]])

    def test_slow_generator_is_rejected_and_partial_data_survives(self):
        with tempfile.TemporaryDirectory() as folder:
            output = pathlib.Path(folder) / 'measurements.json'
            with self.assertRaisesRegex(RuntimeError, 'schedule overrun'):
                self.scheduled_run(.3, output)
            saved = json.loads(output.read_text())
            self.assertFalse(saved['passed'])
            self.assertTrue(saved['http_samples']['4'])


if __name__ == '__main__':
    unittest.main()
