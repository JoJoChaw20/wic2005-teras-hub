import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from automation.c4.deadline import bounded, remaining
from automation.c4.protected_recovery import PROTECTED_MODES, ProtectedRecovery, read_modes
from automation.c4.substrate import C4Lab
from monitoring.live_probe import Result
from monitoring.recovery_controls import denied, identified
from recovery.c4_adapter import OutcomeUnknown
from recovery.guarded import GuardedScheduler, journal


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.client, self.observer, self.persist, self.emit = Mock(), Mock(), Mock(), Mock()
        common = dict(lab_generation="a", worker_generation="b", intent_fingerprint="c",
                      observed_fingerprint="d")
        self.readback = dict(guarded_candidate_ready=True, **common)
        self.decision = dict(reason="verification_evidence_unavailable", tcp_probe_sequence=3, **common)
        self.observer.decide.return_value = self.decision
        self.state = dict(last=None, pending=None)
        self.scheduler = GuardedScheduler(self.client, self.observer, self.state, self.persist, self.emit)

    def tick(self):
        return self.scheduler.tick(lambda: self.readback)

    def test_refusal_and_unconfirmed_history_never_submit(self):
        for reason in ("recovery_disabled", "healthy", "insufficient_eligible_failures", "cooldown",
                       "manual_change", "recovery_halted", "monitoring_unavailable"):
            self.decision["reason"] = reason
            self.assertTrue(self.tick())
        self.decision["reason"] = "verification_evidence_unavailable"
        self.readback["guarded_candidate_ready"] = False
        self.assertTrue(self.tick())
        self.client.submit.assert_not_called()

    def test_durable_pending_before_send_and_no_duplicate(self):
        def submit(*args):
            self.assertIsNotNone(self.state["pending"])
            self.persist.assert_called_once()
            return dict(status="verified", operation_id=self.state["pending"])
        self.client.submit.side_effect = submit
        self.assertTrue(self.tick())
        self.assertIsNone(self.state["pending"])
        self.assertTrue(self.tick())
        self.client.submit.assert_called_once()

    def test_lost_response_uses_same_operation_and_no_unsafe_retry(self):
        self.client.submit.side_effect = OutcomeUnknown("lost")
        self.client.lookup.return_value = None
        self.assertFalse(self.tick())
        operation = self.state["pending"]
        self.assertEqual(self.client.lookup.call_args.args[0], operation)
        self.client.lookup.return_value = dict(status="uncertain", operation_id=operation)
        self.assertFalse(self.tick())
        self.assertEqual(self.client.lookup.call_args.args[0], operation)
        self.client.submit.assert_called_once()

    def test_unverified_response_retains_pending(self):
        self.client.submit.return_value = dict(status="verified", operation_id="one")
        self.client.verification.return_value = None
        self.assertFalse(self.tick())
        self.assertIsNotNone(self.state["pending"])

    def test_pending_record_survives_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            url = Path(temp) / "runner"
            with journal(url) as (state, persist):
                state["pending"] = "a" * 32
                persist(state)
            with journal(url) as (state, _):
                self.assertEqual(state["pending"], "a" * 32)


class GuardedEvidenceTests(unittest.TestCase):
    def test_failed_managed_readback_discards_cached_controls(self):
        engine = Mock(modes_file=None)
        engine.coherent.return_value = nullcontext()
        recovery = ProtectedRecovery(engine, None, None)
        recovery.guarded = True
        recovery.witness = Mock()
        recovery.candidate = recovery.pre_controls = recovery.control_probe = object()
        with patch.object(recovery, "_inspect", side_effect=OSError), self.assertRaises(OSError):
            recovery.state()
        self.assertIsNone(recovery.candidate)
        self.assertIsNone(recovery.pre_controls)
        self.assertIsNone(recovery.control_probe)
        recovery.witness.history.reset.assert_called_once()

    def test_pre_controls_needs_current_generation_revision_and_budget_margin(self):
        engine = Mock(modes_file=None, last_write_ns=2)
        recovery = ProtectedRecovery(engine, None, None)
        recovery.witness = Mock()
        recovery.witness.history.max_age_ns = 15_000_000_000
        recovery.monitor = Mock(worker_generation="worker")
        now = time.monotonic_ns()
        revision = dict(lab_generation="lab", observed_fingerprint="readback")
        recovery.pre_controls = dict(revision, worker_generation="worker", last_write_monotonic_ns=2,
                                     started_monotonic_ns=now - 14_000_000_000)
        self.assertTrue(recovery._controls_fresh(revision))
        self.assertFalse(recovery._controls_fresh(revision, reserve_ns=1_500_000_000))
        recovery.monitor.worker_generation = "restarted"
        self.assertFalse(recovery._controls_fresh(revision))

    def test_bounded_ovs_diff_distinguishes_difference_from_command_error(self):
        lab = object.__new__(C4Lab)
        lab.nodes = {"l1": Mock(pid=123)}
        with patch("automation.c4.substrate.subprocess.Popen") as spawn, bounded(
                time.monotonic_ns() + 1_000_000_000):
            child = spawn.return_value
            child.communicate.return_value = ("-approved", None)
            child.returncode = 2
            self.assertEqual(lab.cmd("l1", "ovs-ofctl", "diff-flows", check=False), "-approved")
            child.returncode = 1
            with self.assertRaises(RuntimeError):
                lab.cmd("l1", "ovs-ofctl", "diff-flows", check=False)

    def test_deadline_refuses_work_after_expiry(self):
        with bounded(time.monotonic_ns() - 1):
            with self.assertRaises(TimeoutError):
                remaining(2)
        self.assertEqual(remaining(2), 2)

    def test_control_rejects_wrong_identity_and_after_handshake_timeout(self):
        with patch("monitoring.recovery_controls.request_identity", return_value=Result(
                "success", identity="b2", connected=True)):
            self.assertFalse(identified(4, 8080, "a2"))
        with patch("monitoring.recovery_controls.request_identity", return_value=Result(
                "timeout", connected=True)):
            self.assertFalse(denied(4, 8081))

    def test_private_and_exact_mode_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "modes.json"
            path.write_text('{"recovery_enabled":true,"manual_change":false,"halted":false}')
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                read_modes(path, PROTECTED_MODES, private=True)
            path.chmod(0o600)
            self.assertTrue(read_modes(path, PROTECTED_MODES, private=True)["recovery_enabled"])
            path.write_text('{"recovery_enabled":true,"recovery_enabled":false,"manual_change":false,"halted":false}')
            with self.assertRaises(ValueError):
                read_modes(path, PROTECTED_MODES, private=True)
