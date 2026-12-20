import json
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from monitoring.live_probe import PROBES, Result, encode
from recovery.live_observer import Observer, ReadOnlyC4, StateUnavailable
from recovery.models import Evidence, ISOLATION_CONTEXT, POLICY_CONTEXT, PORT_CONTEXT, NetworkState, Policy
from recovery.safeguards import Settings


NS = 1_000_000_000
LAB = "a" * 32
WORKER = "b" * 32
INTENT = "c" * 64
OBSERVED = "d" * 64


class LiveObserverTests(unittest.TestCase):
    def setUp(self):
        self.mono, self.wall = time.monotonic_ns() - 12 * NS, time.time_ns() - 12 * NS
        self.settings = Settings()
        self.baseline = Policy.from_intent(Path("intent/teras-hub.yaml"))
        self.entries = []
        self.report = None
        self.state = dict(lab_generation=LAB, intent_fingerprint=INTENT, observed_fingerprint=OBSERVED,
                          scope="exact_missing_rule_10", admission_enabled=False, observation_safety=None)
        self.clock = 1
        self.state_reader = Mock(side_effect=self.readback, spec_set=["__call__"])
        self.observer = Observer(self.settings, self.baseline, self.state_reader, lambda: self.report,
                                 verification=self.control)

    def control(self, state, rows):
        at = (self.wall + int((self.clock - 0.1) * NS)) / NS
        return NetworkState("live", state.observed, "openflow", True, True, True, True,
                            self.observer.detector.expected_missing,
                            *(Evidence("protected_readback", context, at)
                              for context in (POLICY_CONTEXT, PORT_CONTEXT, ISOLATION_CONTEXT)))

    def readback(self):
        end = self.mono + int(self.clock * NS)
        return self.state | {"readback": dict(worker_generation=WORKER, last_write_monotonic_ns=self.mono,
                                             started_monotonic_ns=end - 1_000_000,
                                             completed_monotonic_ns=end)}

    def cycle(self, primary=None, *, denied=None, scope_generation=LAB):
        sequence = len(self.entries)
        for index, probe in enumerate(PROBES):
            if probe.port is None:
                result = Result("success", 0.5)
            elif probe.port == 8081:
                result = denied or Result("timeout", connected=False)
            else:
                result = (primary or Result("timeout", connected=False)) if probe.family == 4 else \
                    Result("success", identity="a2", connected=True)
            offset = int((sequence // 6 * 3 + index / 10 + 0.1) * NS)
            start = self.mono + offset, self.wall + offset
            end = tuple(value + 5_000_000 for value in start)
            self.entries.append(json.loads(encode(probe, result, len(self.entries) + 1, scope_generation,
                                                  WORKER, started=start, completed=end)))
        self.report = dict(schema_version=2, status="running", reason=None, cleanup_failed=False,
                           lab_generation=scope_generation, worker_generation=WORKER, worker_pid=101,
                           listener_pids=list(range(102, 110)), listener_returncodes=[None] * 8,
                           worker_returncode=None, namespace_pids={"a1": 51, "a2": 52, "b1": 53, "b2": 54},
                           last_sequence=len(self.entries), observations=self.entries[-6:],
                           history=dict(valid=True, capacity=96, first_sequence=1, evicted_through_sequence=0,
                                        entries=self.entries.copy()),
                           expires_monotonic_ns=self.entries[-6]["completed_monotonic_ns"] + 20 * NS)

    def decision(self, seconds):
        self.clock = seconds
        mono, wall = self.mono + int((seconds + 0.01) * NS), self.wall + int((seconds + 0.01) * NS)
        with (patch("recovery.live_observer.time.monotonic_ns", return_value=mono),
              patch("recovery.live_observer.time.time", return_value=wall / NS),
              patch("monitoring.live_history.clock_sample", return_value=(mono, wall))):
            result = self.observer.decide()
        self.assertFalse(result["mutation_submitted"])
        self.assertFalse(result["operation_executed"])
        return result

    def establish(self, result=None):
        self.cycle(result)
        self.assertEqual(self.decision(1)["reason"], "awaiting_readback_bracket")
        self.cycle(result)
        return self.decision(4)

    def test_healthy_dual_stack_with_expected_denial(self):
        self.state["scope"] = "in_sync"
        record = self.establish(Result("success", identity="a2", connected=True))
        self.assertEqual((record["reason"], record["global_sequence"], record["tcp_probe_sequence"]),
                         ("healthy", 12, 2))
        self.assertEqual(record["observed_fingerprint"], OBSERVED)

    def test_guarded_recovery_refuses_down_or_unknown_research_evidence(self):
        for status, health in (("fresh", "down"), ("fresh", "unknown"), ("unavailable", "unknown")):
            with self.subTest(status=status, health=health):
                raw = self.readback() | {
                    "admission_enabled": True,
                    "monitoring": {"research": {"status": status, "health": health}},
                }
                read_history = Mock()
                observer = Observer(self.settings, self.baseline, Mock(return_value=raw), read_history,
                                    guarded=True)
                now = self.mono + int(1.01 * NS)
                with patch("recovery.live_observer.time.monotonic_ns", return_value=now):
                    result = observer.decide()
                self.assertEqual(result["reason"], "research_service_not_healthy")
                read_history.assert_not_called()

    def test_guarded_recovery_disabled_precedes_missing_research_observations(self):
        raw = self.readback() | {
            "admission_enabled": False,
            "monitoring": {"research": {"status": "unavailable", "health": "unknown"}},
        }
        read_history = Mock()
        observer = Observer(self.settings, self.baseline, Mock(return_value=raw), read_history, guarded=True)
        with patch("recovery.live_observer.time.monotonic_ns", return_value=self.mono + int(1.01 * NS)):
            result = observer.decide()
        self.assertEqual(result["reason"], "recovery_disabled")
        read_history.assert_not_called()

    def test_three_distinct_attested_failures_and_duplicate_poll(self):
        self.assertEqual(self.establish()["eligible_failures"], 1)
        self.assertEqual(self.decision(4.5)["eligible_failures"], 1)
        self.cycle()
        self.assertEqual(self.decision(7)["eligible_failures"], 2)
        self.cycle()
        record = self.decision(10)
        self.assertEqual((record["reason"], record["eligible_failures"]), ("hypothetically_eligible", 3))
        self.assertEqual(self.decision(10.5)["eligible_failures"], 3)
        self.observer.verification = None
        self.assertEqual(self.decision(11)["reason"], "verification_evidence_unavailable")

    def test_revision_change_drops_spanning_observations(self):
        self.establish()
        self.state["observed_fingerprint"] = "e" * 64
        self.cycle()
        self.assertEqual(self.decision(7)["reason"], "revision_or_generation_changed")
        self.assertEqual(self.decision(7.2)["reason"], "awaiting_attested_observations")
        self.cycle()
        self.assertEqual(self.decision(10)["eligible_failures"], 1)

    def test_admission_witness_uses_the_most_recent_complete_failure_threshold(self):
        self.observer.verification = None
        self.establish()
        self.cycle()
        self.decision(7)
        self.cycle()
        self.decision(10)
        self.cycle()
        record = self.decision(13)
        self.assertEqual(record["eligible_failures"], 4)
        self.assertEqual(record["first_required_failure_monotonic_ns"],
                         self.entries[13]["completed_monotonic_ns"])

    def test_managed_write_with_same_fingerprints_invalidates_old_evidence(self):
        self.establish()
        actual = self.readback
        def changed():
            record = actual()
            record["readback"]["last_write_monotonic_ns"] += 5 * NS
            return record
        self.state_reader.side_effect = changed
        self.cycle()
        self.assertEqual(self.decision(7)["reason"], "revision_or_generation_changed")

    def test_outside_scope_and_missing_reply_are_ineligible(self):
        self.establish()
        self.state["scope"] = "outside_scope"
        self.cycle()
        self.assertEqual(self.decision(7)["reason"], "ineligible_network_drift")

    def test_wrong_identity_and_infrastructure_failure(self):
        self.establish()
        self.cycle(Result("unexpected_identity", identity="b2", connected=True))
        self.assertEqual(self.decision(7)["reason"], "endpoint_identity_mismatch")
        self.cycle(Result("infrastructure_failure", connected=False))
        self.assertEqual(self.decision(10)["reason"], "monitoring_infrastructure_failure")

    def test_modes_persistent_halt_cooldown_and_attempt_limit(self):
        self.cycle()
        for reason in ("maintenance", "manual_change", "recovery_halted", "cooldown", "attempt_limit"):
            with self.subTest(reason=reason):
                self.state["observation_safety"] = reason
                self.assertEqual(self.decision(1)["reason"], reason)

    def test_expiry_and_invalid_retained_sequence(self):
        self.establish()
        self.assertEqual(self.decision(25)["reason"], "monitoring_stale")
        self.report["history"]["entries"].pop(0)
        self.assertEqual(self.decision(26)["reason"], "invalid_history")
        self.report = {}
        self.assertEqual(self.decision(27)["reason"], "invalid_history")

    def test_unverifiable_state_failed_auth_and_obsolete_generation(self):
        self.cycle(scope_generation="e" * 32)
        self.assertEqual(self.decision(1)["reason"], "generation_mismatch")
        self.state_reader.return_value = {"admission_enabled": True}
        self.state_reader.side_effect = None
        self.assertEqual(self.decision(2)["reason"], "c4_state_unverifiable")
        self.state_reader.side_effect = StateUnavailable("c4_authentication_or_authorization_failed")
        self.assertEqual(self.decision(3)["reason"], "c4_authentication_or_authorization_failed")

    def test_inconclusive_tcp_and_unexpected_denial_allowance(self):
        self.establish()
        self.cycle(Result("timeout", connected=True))
        self.assertEqual(self.decision(7)["reason"], "service_unknown")
        self.cycle(denied=Result("success", identity="a2", connected=True))
        self.assertEqual(self.decision(10)["reason"], "unexpected_8081_allowance")

    def test_http_client_exposes_only_authenticated_get(self):
        with patch("recovery.live_observer.http.client.HTTPConnection") as connection:
            reply = connection.return_value.getresponse.return_value
            reply.status, reply.read.return_value = 200, b"{}"
            client = ReadOnlyC4("x" * 43, 8767)
            self.assertEqual(client.read(), {})
            method, route = connection.return_value.request.call_args.args
            self.assertEqual((method, route), ("GET", "/recovery/state"))
            self.assertFalse(any(hasattr(client, name) for name in ("plan", "apply", "submit")))
