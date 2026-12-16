"""Capture retries must preserve failed evidence and never mask policy failures."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from comparison.probes import packet_matrix


class CaptureTests(unittest.TestCase):
    def collect(self, lab, directory):
        directory.mkdir(parents=True)
        (directory / 'raw.pcap').write_bytes(b'original evidence')
        if directory.name == 'attempt-01':
            raise ValueError('Incomplete or unreliable capture: pending packets')
        return [{'passed': True}]

    def test_incomplete_attempt_is_preserved_before_success(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'baseline'
            with patch('comparison.probes._packet_matrix', side_effect=self.collect), \
                 patch('comparison.evidence.check_matrix') as verify:
                self.assertEqual(packet_matrix(None, target), [{'passed': True}])
            self.assertEqual((target / 'raw.pcap').read_bytes(), b'original evidence')
            self.assertTrue((Path(folder) / 'baseline-capture-attempts' /
                             'attempt-01' / 'capture-error.txt').exists())
            verify.assert_called_once()

    def test_policy_failure_is_never_retried(self):
        with patch('comparison.probes._packet_matrix', side_effect=AssertionError('denial failed')) as run:
            with self.assertRaisesRegex(AssertionError, 'denial failed'):
                packet_matrix(None, Path('unused'))
            self.assertEqual(run.call_count, 1)

    def test_capture_retries_are_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            def fail(lab, directory):
                directory.mkdir(parents=True)
                raise ValueError('Incomplete or unreliable capture: pending packets')
            with patch('comparison.probes._packet_matrix', side_effect=fail) as run:
                with self.assertRaises(ValueError):
                    packet_matrix(None, Path(folder) / 'baseline')
            self.assertEqual(run.call_count, 3)
