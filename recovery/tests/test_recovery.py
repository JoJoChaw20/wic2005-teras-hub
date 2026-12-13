import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from recovery.__main__ import INTENT, SimulatedClock
from recovery.audit import AuditLog, webhook_server
from recovery.c4_adapter import SimulatedC4
from recovery.detector import Detector
from recovery.executor import RecoveryEngine
from recovery.journal import Journal
from recovery.models import (Change, FORWARD, Modes, NetworkState, Policy, RECOVERY_SCOPE as SCOPE,
                             REPLY, Rule, TcpObservation, Verification)
from recovery.monitoring import PrometheusMonitoring, SimulatedMonitoring
from recovery.safeguards import Settings
from recovery.verifier import verify


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(self.temp)
        self.clock = SimulatedClock()
        self.settings = Settings()
        self.baseline = Policy.from_intent(INTENT)
        self.detector = Detector(self.baseline, "simulated", self.settings.max_sample_age)
        self.initial = NetworkState("simulated", "initial", "openflow", True, True, True, True,
                                    self.detector.expected_missing)
        self.monitor = SimulatedMonitoring(self.clock.wall, self.clock.advance)
        self.backend = SimulatedC4(self.initial, self.baseline, self.monitor, self.clock.monotonic)
        self.adapter = Mock(spec=SimulatedC4, wraps=self.backend)
        self.adapter.environment = "simulated"
        self.adapter.evidence_source = self.backend.evidence_source
        self.log = AuditLog(self.directory, "simulated", self.clock.wall)
        self.journal = Journal.provision(self.directory / "recovery.db", "simulated", SCOPE)
        self.switches = Mock(return_value=Modes())
        self.engine = self.make_engine()

    def make_engine(self, notify=None):
        return RecoveryEngine(self.detector, self.settings, self.monitor, self.adapter, self.switches,
                              self.journal, self.log, self.clock.wall, self.clock.monotonic, notify)

    def reopen_journal(self):
        return Journal(self.journal.path, "simulated", SCOPE, self.journal.identity)

    def tick(self, count=3):
        outcome = self.engine.tick()
        for _ in range(count - 1):
            self.clock.advance(2)
            outcome = self.engine.tick()
        return outcome

    def assert_refused(self, reason, count=1):
        before = self.backend.state
        result = self.tick(count)
        self.assertEqual((result.status, result.reason), ("refused", reason))
        self.adapter.apply.assert_not_called()
        self.assertEqual(before, self.backend.state)
        return result

    def assert_drift_halts(self, count=1):
        result = self.tick(count)
        self.assertEqual((result.status, result.reason), ("halted", "unexpected_policy"))
        self.adapter.apply.assert_not_called()
        self.assertEqual(self.journal.state()["halt_reason"], "unexpected_policy")
        return result

    def test_only_forward_rule_is_restored_after_three_distinct_failures(self):
        self.assertEqual(self.tick(2).status, "waiting")
        self.adapter.apply.assert_not_called()
        self.clock.advance(2)
        result = self.engine.tick()
        self.assertEqual(result.status, "recovered")
        self.assertEqual(self.backend.state.policy, self.baseline)
        self.assertIn(REPLY, self.initial.policy.rules)
        self.assertEqual(self.adapter.apply.call_args.args[0].changes, (Change("add", "a1", FORWARD),))
        self.assertEqual([call[0] for call in self.adapter.method_calls],
                         ["read", "read", "read", "check", "plan", "read", "read", "apply", "verify"])
        records = [json.loads(line) for line in (self.directory / "audit.jsonl").read_text().splitlines()]
        self.assertEqual([record["event"] for record in records],
                         ["waiting", "waiting", "eligible", "pre_change_verified", "applied", "recovered"])
        self.assertTrue(all(record["environment"] == "simulated" for record in records))

    def test_refuses_tcp_failure_with_policy_intact(self):
        self.backend.state = replace(self.initial, policy=self.baseline)
        self.assert_refused("policy_intact")

    def test_refuses_missing_reply_and_multiple_missing_rules(self):
        for rules in (self.baseline.rules, self.initial.policy.rules):
            with self.subTest(rules=rules):
                policy = replace(self.baseline, rules=tuple(rule for rule in rules if rule != REPLY))
                self.backend.state = replace(self.initial, policy=policy)
                result = self.assert_drift_halts()
                self.journal.reconcile(result.operation_id, self.clock.wall())

    def test_refuses_additional_permissive_rule_or_ipv6_change(self):
        permissive = Rule.from_mapping(dict(id=999, action="allow", family="ipv4"))
        ipv6_changed = tuple(replace(rule, match="changed") if rule.id == 20 else rule
                             for rule in self.initial.policy.rules)
        policies = (
            replace(self.initial.policy, rules=self.initial.policy.rules + (permissive,)),
            replace(self.initial.policy, rules=ipv6_changed),
            replace(self.initial.policy, default_action="allow"),
        )
        for policy in policies:
            self.backend.state = replace(self.initial, policy=policy)
            result = self.assert_drift_halts()
            self.journal.reconcile(result.operation_id, self.clock.wall())

    def test_refuses_unhealthy_c4_unsafe_network_or_wrong_backend(self):
        for changes, reason in (
            (dict(healthy=False), "c4_unhealthy"),
            (dict(port_8081_blocked=False), "port_8081_unverified"),
            (dict(tenants_isolated=False), "tenant_isolation_unverified"),
            (dict(other_policy_clean=False), "unexpected_policy"),
            (dict(backend="nftables"), "backend_unsupported"),
        ):
            with self.subTest(reason=reason):
                self.backend.state = replace(self.initial, **changes)
                if reason == "unexpected_policy":
                    result = self.assert_drift_halts()
                    self.journal.reconcile(result.operation_id, self.clock.wall())
                else:
                    self.assert_refused(reason)

    def test_refuses_stale_missing_or_unknown_monitoring(self):
        data = self.monitor.read(None)
        cases = (
            (None, "monitoring_unavailable"),
            (replace(data, tcp_stale=True), "monitoring_stale"),
            (replace(data, icmp_at=data.icmp_at - 16), "monitoring_stale"),
            (replace(data, scrape_up=False), "monitoring_unavailable"),
            (replace(data, environment="live"), "monitoring_unavailable"),
            (replace(data, link_up=0), "network_unhealthy"),
            (replace(data, tcp_up=-1), "service_unknown"),
        )
        for sample, reason in cases:
            with self.subTest(reason=reason), patch.object(self.monitor, "read", return_value=sample):
                self.assert_refused(reason)

    def test_refuses_c4_io_error_and_malformed_state(self):
        self.adapter.read.side_effect = ConnectionError("token=never-write-this")
        self.assert_refused("c4_read_failed")
        self.adapter.read.side_effect = None
        self.adapter.read.return_value = {"policy": "incomplete"}
        self.assert_refused("c4_state_invalid")
        for file in ("audit.jsonl", "alerts.jsonl"):
            self.assertNotIn("never-write-this", (self.directory / file).read_text())

    def test_refuses_extra_changes_after_plan(self):
        original = self.backend.plan
        self.adapter.plan.side_effect = lambda *args: replace(
            result := original(*args), changes=result.changes + (Change("add", "a1", REPLY),)
        )
        self.assert_refused("unexpected_plan", count=3)

    def test_simulator_rejects_a_replaced_approval_without_changing_state(self):
        changes = (Change("add", "a1", FORWARD),)
        old = self.backend.plan(changes, self.initial.revision, 10)
        current = self.backend.plan(changes, self.initial.revision, 10)
        self.assertNotEqual(old.approval_id, current.approval_id)
        self.assertFalse(self.backend.apply(old, "obsolete-operation", 10))
        self.assertEqual(self.backend.state, self.initial)

    def test_refuses_changed_policy_revision_on_pre_apply_read(self):
        def changed_revision(deadline):
            state = self.backend.read(deadline)
            return replace(state, revision="new") if self.adapter.read.call_count == 5 else state

        self.adapter.read.side_effect = changed_revision
        self.assert_refused("policy_revision_changed", count=3)

    def test_refuses_maintenance_experiments_and_missing_mode_switches(self):
        for modes, reason in ((Modes(maintenance=True), "maintenance"),
                              (Modes(experiment=True), "experiment"), (None, "mode_switches_unavailable")):
            self.switches.return_value = modes
            self.assert_refused(reason)
        self.adapter.read.assert_not_called()

    def test_rechecks_switches_immediately_before_apply(self):
        self.switches.side_effect = [Modes()] * 3 + [Modes(maintenance=True)]
        self.assert_refused("maintenance", count=3)

    def test_cooldown_survives_reopening_journal(self):
        self.record_attempt("older")
        self.journal = self.reopen_journal()
        self.engine = self.make_engine()
        self.assert_refused("cooldown", count=3)

    def test_attempt_limit_applies_after_cooldown(self):
        self.record_attempt("first")
        self.clock.advance(60)
        self.record_attempt("second")
        self.clock.advance(60)
        self.assert_refused("attempt_limit", count=3)
        self.clock.advance(600)
        self.assertIsNone(self.journal.claim("outside-window", self.clock.wall(), self.settings))

    def record_attempt(self, name):
        self.assertIsNone(self.journal.claim(name, self.clock.wall(), self.settings))
        self.journal.begin_attempt(name, self.clock.wall())
        self.journal.finish(name, self.clock.wall(), "recovered", "fixture")

    def test_refuses_while_another_writer_holds_durable_claim(self):
        other = self.reopen_journal()
        self.assertIsNone(other.claim("other-writer", self.clock.wall(), self.settings))
        self.assert_refused("writer_active", count=3)

    def test_duplicate_and_too_close_checks_do_not_count_as_failures(self):
        repeated = self.monitor.read(None)
        with patch.object(self.monitor, "read", return_value=repeated):
            self.assertEqual(self.tick(3).status, "waiting")
        self.engine.streak.reset()
        self.clock.advance(1)
        self.assertEqual(self.tick(1).status, "waiting")
        for _ in range(2):
            self.clock.advance(0.25)
            self.monitor.record()
            self.assertEqual(self.tick(1).status, "waiting")
        self.adapter.apply.assert_not_called()

    def test_apply_failure_halts_and_records_alert_without_retry(self):
        self.adapter.apply.side_effect = OSError("password=do-not-log")
        result = self.tick()
        self.assertEqual((result.status, result.reason), ("halted", "apply_failed"))
        self.assert_halted_after_failure(result)
        self.assertNotIn("do-not-log", (self.directory / "alerts.jsonl").read_text())
        self.adapter.verify.assert_not_called()

    def test_verification_failure_halts_and_records_alert(self):
        original = self.backend.verify

        def unsafe_verification(*args):
            result = original(*args)
            return replace(result, state=replace(result.state, port_8081_blocked=False))

        self.adapter.verify.side_effect = unsafe_verification
        result = self.tick()
        self.assertEqual((result.status, result.reason), ("halted", "port_8081_unverified"))
        self.assert_halted_after_failure(result)

    def test_pre_change_tcp_sample_cannot_verify_recovery(self):
        data = replace(self.monitor.read(None), tcp_up=1)
        original = self.backend.verify

        def verify_with_old_tcp(*args):
            result = original(*args)
            self.monitor.read = Mock(return_value=data)
            return result

        self.adapter.verify.side_effect = verify_with_old_tcp
        result = self.tick(3)
        self.assertEqual((result.status, result.reason), ("halted", "post_change_tcp_unverified"))

    def test_rejects_stale_post_change_negative_and_isolation_checks(self):
        original = self.backend.verify
        def stale_checks(*args):
            result = original(*args)
            state = result.state
            return replace(result, state=replace(state, port_evidence=replace(state.port_evidence, at=args[1]),
                                                 isolation_evidence=replace(state.isolation_evidence, at=args[1])))

        self.adapter.verify.side_effect = stale_checks
        result = self.tick()
        self.assertEqual((result.status, result.reason), ("halted", "port_evidence_invalid"))

    def test_mixed_live_and_simulated_inputs_cannot_start(self):
        self.adapter.environment = "live"
        with self.assertRaisesRegex(ValueError, "same environment"):
            self.make_engine()
        self.adapter.apply.assert_not_called()

    def test_apply_timeout_halts_with_unknown_outcome(self):
        self.adapter.apply.side_effect = lambda *args: self.clock.advance(self.settings.operation_timeout) or True
        result = self.tick()
        self.assertEqual((result.status, result.reason), ("halted", "operation_timeout"))
        self.assert_halted_after_failure(result)
        self.adapter.verify.assert_not_called()

    def test_preflight_timeout_performs_no_apply(self):
        self.adapter.plan.side_effect = TimeoutError
        self.assert_refused("operation_timeout", count=3)

    def assert_halted_after_failure(self, result):
        alert = json.loads((self.directory / "alerts.jsonl").read_text().splitlines()[-1])
        self.assertEqual(alert["operation_id"], result.operation_id)
        self.assertEqual(alert["reason"], result.reason)
        self.clock.advance(self.settings.attempt_window)
        self.monitor.tcp_up = 0
        self.backend.state = self.initial
        self.assertEqual(self.tick().reason, "recovery_halted")
        self.adapter.apply.assert_called_once()

    def test_initial_drift_latches_after_removal_and_restart(self):
        changed_reply = tuple(replace(rule, match="changed") if rule == REPLY else rule
                              for rule in self.initial.policy.rules)
        for rules in (self.initial.policy.rules + (Rule(99, "unexpected allow"),), changed_reply):
            self.backend.state = replace(self.initial, policy=replace(self.initial.policy, rules=rules))
            result = self.assert_drift_halts()
            self.backend.state = self.initial
            self.assert_refused("recovery_halted")
            self.journal = self.reopen_journal()
            self.engine = self.make_engine()
            self.assert_refused("recovery_halted", count=3)
            with self.assertRaises(ValueError):
                self.journal.reconcile("wrong-operation", self.clock.wall())
            self.journal.reconcile(result.operation_id, self.clock.wall())
            self.assertIsNone(self.journal.state()["halted"])
        self.adapter.apply.assert_not_called()

    def test_final_readback_drift_latches_after_removal_and_restart(self):
        def changed_final_read(deadline):
            state = self.backend.read(deadline)
            if self.adapter.read.call_count == 5:
                return replace(state, policy=replace(state.policy, rules=state.policy.rules + (Rule(99, "extra"),)))
            return state

        self.adapter.read.side_effect = changed_final_read
        self.assert_drift_halts(count=3)
        self.adapter.read.side_effect = None
        self.journal = self.reopen_journal()
        self.engine = self.make_engine()
        self.assert_refused("recovery_halted", count=3)

    def test_switches_flipped_after_preparation_refuse_apply(self):
        original_audit = self.log.audit
        for key in ("maintenance", "experiment"):
            with self.subTest(key=key):
                self.switches.return_value = Modes()

                def late_switch(operation_id, event, reason):
                    original_audit(operation_id, event, reason)
                    if event == "pre_change_verified":
                        self.switches.return_value = Modes(**{key: True})

                with patch.object(self.log, "audit", side_effect=late_switch):
                    result = self.assert_refused(key, count=3)
                with self.journal.transaction(write=False) as db:
                    self.assertEqual(db.execute("SELECT status, reason FROM outcomes WHERE id = ?",
                                                (result.operation_id,)).fetchone(), ("refused", key))
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone(), (0,))
                self.clock.advance(2)

    def test_observation_spacing_applies_even_when_polls_are_two_seconds_apart(self):
        now = self.clock.wall()
        for seq in range(1, 4):
            at = now + (seq - 1) * 0.25
            history = tuple(TcpObservation(i, now + (i - 1) * 0.25, 0) for i in range(1, seq + 1))
            data = replace(self.monitor.read(None), tcp_at=at, tcp_history=history)
            with patch.object(self.monitor, "read", return_value=data):
                self.assertEqual(self.tick(1).status, "waiting")
            self.clock.advance(2)
        self.adapter.apply.assert_not_called()

    def test_unpolled_success_resets_failure_streak(self):
        self.assertEqual(self.tick(2).status, "waiting")
        self.clock.advance(0.5)
        self.monitor.tcp_up = 1
        self.monitor.record()
        self.clock.advance(1.5)
        self.monitor.tcp_up = 0
        self.assertEqual(self.tick(2).status, "waiting")
        self.adapter.apply.assert_not_called()
        self.clock.advance(2)
        self.assertEqual(self.tick(1).status, "recovered")

    def test_missing_out_of_order_future_and_duplicate_history_is_refused(self):
        self.clock.advance(4)
        data = self.monitor.read(None)
        at = data.tcp_at
        for history, reason in (
            (None, "monitoring_history_unavailable"),
            ((TcpObservation(1, at, 0), TcpObservation(2, at - 1, 0)), "monitoring_history_invalid"),
            ((TcpObservation(1, at + 1, 0),), "monitoring_history_invalid"),
            ((TcpObservation(1, at, 0), TcpObservation(2, at, 0)), "monitoring_history_invalid"),
            ((TcpObservation(1, "bad", 0),), "monitoring_history_invalid"),
            ((TcpObservation(1, at - 1, 0), TcpObservation(3, at, 0)), "monitoring_history_invalid"),
        ):
            with self.subTest(history=history), patch.object(self.monitor, "read",
                                                            return_value=replace(data, tcp_history=history)):
                self.assert_refused(reason)

    def test_expired_streak_observations_cannot_be_reused(self):
        self.assertEqual(self.tick(2).status, "waiting")
        self.clock.advance(16)
        self.assertEqual(self.tick(1).status, "waiting")
        self.adapter.apply.assert_not_called()

    def test_reader_cannot_rewind_to_an_older_well_formed_history(self):
        earlier = self.monitor.read(None)
        self.assertEqual(self.tick(2).status, "waiting")
        with patch.object(self.monitor, "read", return_value=earlier):
            self.assert_refused("monitoring_history_invalid")

    def test_final_switch_read_cannot_age_observations_past_freshness(self):
        def delayed_read(deadline):
            if self.adapter.read.call_count == 5:
                self.clock.advance(1)
            return self.backend.read(deadline)

        def delayed_switch():
            if self.switches.call_count == 4:
                self.clock.advance(self.settings.max_sample_age - 0.5)
            return Modes()

        self.adapter.read.side_effect = delayed_read
        self.switches.side_effect = delayed_switch
        self.assert_refused("monitoring_stale", count=3)

    def test_lost_apply_acknowledgement_keeps_halt_after_restart(self):
        def lost_ack(*args):
            self.assertTrue(self.backend.apply(*args))
            raise ConnectionError("secret-do-not-store")

        self.adapter.apply.side_effect = lost_ack
        result = self.tick()
        self.assertEqual(self.backend.state.policy, self.baseline)
        self.assertEqual(result.reason, "apply_failed")
        self.journal = self.reopen_journal()
        self.engine = self.make_engine()
        self.assert_halted_after_failure(result)

    def test_verification_timeout_latches(self):
        self.adapter.verify.side_effect = TimeoutError
        result = self.tick()
        self.assertEqual((result.status, result.reason), ("halted", "operation_timeout"))
        self.assert_halted_after_failure(result)

    def test_audit_and_webhook_errors_preserve_reason_and_pending_delivery(self):
        notify = Mock(side_effect=OSError("webhook-secret"))
        self.engine = self.make_engine(notify)
        original_audit = self.log.audit

        def broken_terminal_audit(operation_id, event, reason):
            if event == "halted":
                raise OSError("audit-secret")
            original_audit(operation_id, event, reason)

        self.adapter.apply.side_effect = ConnectionError("adapter-secret")
        with patch.object(self.log, "audit", side_effect=broken_terminal_audit):
            result = self.tick()
        self.assertEqual((result.status, result.reason), ("halted", "apply_failed"))
        self.assertEqual(self.journal.state()["halt_reason"], "apply_failed")
        self.journal = self.reopen_journal()
        self.assertEqual(self.journal.pending(), [(result.operation_id, "apply_failed")])
        notify.assert_called_once_with(result.operation_id, "apply_failed")
        delivery = Mock(return_value=True)
        state, pending = self.make_engine(delivery).startup()
        self.assertEqual(state["halted"], result.operation_id)
        self.assertEqual(pending, [(result.operation_id, "apply_failed")])
        delivery.assert_called_once_with(result.operation_id, "apply_failed")
        self.assertFalse(self.journal.pending())
        with self.journal.transaction(write=False) as db:
            self.assertEqual(db.execute("SELECT notification FROM outcomes WHERE id = ?",
                                        (result.operation_id,)).fetchone(), ("delivered",))
        self.assertNotIn("-secret", (self.directory / "audit.jsonl").read_text())


class ConnectorTests(unittest.TestCase):
    def test_prometheus_reader_uses_exact_series_and_rejects_ambiguous_data(self):
        source = PrometheusMonitoring("http://127.0.0.1:9090", "exporter:9108", "192.0.2.2",
                                      monotonic=lambda: 0, wall=lambda: 100)
        samples = []
        for (name, probe), labels in source.metrics.items():
            value = 99 if "timestamp" in name else 0 if "stale" in name or name == "teras_probe_tcp_up" else 1
            samples.append({"metric": {"__name__": name, **labels}, "value": [100, str(value)]})
        document = {"status": "success", "data": {"resultType": "vector", "result": samples}}
        with patch("recovery.monitoring.urlopen") as request:
            response = request.return_value.__enter__.return_value
            response.read.return_value = json.dumps(document).encode()
            reading = source.read(1)
            query = parse_qs(urlsplit(request.call_args.args[0]).query)["query"][0]
            self.assertIn('source="a1"', query)
            self.assertIn('port="8080"', query)
            self.assertEqual((reading.tcp_up, reading.tcp_at, reading.scrape_at), (0, 99, 99))
            self.assertIsNone(reading.tcp_history)
            for bad in (samples + [samples[0]], samples[:-1]):
                document["data"]["result"] = bad
                response.read.return_value = json.dumps(document).encode()
                with self.assertRaises(ValueError):
                    source.read(1)

    def test_loopback_webhook_records_only_sanitized_alert(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with webhook_server(AuditLog(path, "simulated"), 0) as server:
                worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
                worker.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/alerts"
                    with urlopen(Request(url, data=b'{"status":"firing","secret":"do-not-log"}'), timeout=2) as response:
                        self.assertEqual(response.status, 204)
                    with self.assertRaises(HTTPError) as error:
                        urlopen(Request(url, data=b'{"status":"invalid"}'), timeout=2)
                    self.assertEqual(error.exception.code, 400)
                finally:
                    server.shutdown()
                    worker.join(2)
            output = (path / "alerts.jsonl").read_text()
            self.assertNotIn("do-not-log", output)
            self.assertEqual(json.loads(output)["reason"], "webhook_firing")


class VerificationTests(unittest.TestCase):
    def setUp(self):
        baseline = Policy.from_intent(INTENT)
        self.clock = SimulatedClock()
        self.monitor = SimulatedMonitoring(self.clock.wall, self.clock.advance)
        state = NetworkState("simulated", "verified", "openflow", True, True, True, True, baseline)
        self.adapter = SimulatedC4(state, baseline, self.monitor, self.clock.monotonic)
        self.after = self.clock.wall()
        self.clock.advance(19)
        self.monitor.tcp_up = 1
        self.data = self.monitor.read(None)
        self.result = self.adapter.read(20)
        self.baseline = baseline

    def verdict(self, state=None, monitor=None, operation_id="operation"):
        return verify(Verification(operation_id, self.result if state is None else state),
                      self.data if monitor is None else monitor,
                      self.baseline, "operation", self.monitor.identity, self.adapter.evidence_source,
                      self.after, self.clock.wall(), 15)

    def test_fresh_independent_and_correlated_evidence_passes(self):
        self.assertIsNone(self.verdict())

    def test_expired_and_future_evidence_are_rejected_field_by_field(self):
        for field in ("policy", "port", "isolation"):
            evidence = getattr(self.result, f"{field}_evidence")
            for at in (self.after + 1, self.clock.wall() + 1):
                with self.subTest(field=field, at=at):
                    state = replace(self.result, **{f"{field}_evidence": replace(evidence, at=at)})
                    self.assertEqual(self.verdict(state), f"{field}_evidence_invalid")

    def test_rejects_missing_wrong_source_or_wrong_context_evidence(self):
        evidence = self.result.isolation_evidence
        for invalid in (None, replace(evidence, context="wrong"), replace(evidence, source="wrong")):
            self.assertEqual(self.verdict(replace(self.result, isolation_evidence=invalid)),
                             "isolation_evidence_invalid")

    def test_wrong_operation_or_probe_identity_is_rejected(self):
        self.assertEqual(self.verdict(operation_id="other"), "verification_invalid")
        wrong = replace(self.data, identity=replace(self.monitor.identity, port=8081))
        self.assertEqual(self.verdict(monitor=wrong), "monitoring_identity_mismatch")


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / "recovery.db"

    def test_open_missing_journal_does_not_create_it(self):
        with self.assertRaises(FileNotFoundError):
            Journal(self.path, "simulated", SCOPE, "expected")
        self.assertFalse(self.path.exists())

    def test_explicit_provisioning_rejects_existing_or_wrong_scope(self):
        journal = Journal.provision(self.path, "simulated", SCOPE)
        with self.assertRaises(FileExistsError):
            Journal.provision(self.path, "simulated", SCOPE)
        with self.assertRaises(ValueError):
            Journal(self.path, "simulated", "wrong", journal.identity)
        self.assertIsNone(Journal(self.path, "simulated", SCOPE, journal.identity).state()["active"])

    def test_corrupt_journal_fails_closed(self):
        journal = Journal.provision(self.path, "simulated", SCOPE)
        self.path.write_bytes(b"not an SQLite database")
        with self.assertRaises((sqlite3.DatabaseError, ValueError)):
            Journal(self.path, "simulated", SCOPE, journal.identity)

    def test_replacement_and_same_id_copy_fail_closed(self):
        journal = Journal.provision(self.path, "simulated", SCOPE)
        archived = self.path.with_suffix(".archived")
        self.path.rename(archived)
        self.path.write_bytes(archived.read_bytes())
        with self.assertRaisesRegex(ValueError, "file identity"):
            Journal(self.path, "simulated", SCOPE, journal.identity)

    def test_process_interruption_preserves_active_claim_and_attempt(self):
        journal = Journal.provision(self.path, "simulated", SCOPE)
        script = """
import os, sys
from recovery.journal import Journal
from recovery.safeguards import Settings
journal = Journal(sys.argv[1], 'simulated', sys.argv[2], sys.argv[3])
assert journal.claim('interrupted', 10, Settings()) is None
journal.begin_attempt('interrupted', 10)
os._exit(0)
"""
        subprocess.run([sys.executable, "-B", "-c", script, str(self.path), SCOPE, journal.identity],
                       check=True, timeout=15)
        reopened = Journal(self.path, "simulated", SCOPE, journal.identity)
        self.assertEqual((reopened.state()["active"], reopened.state()["attempt_started"]), ("interrupted", 10))
        self.assertEqual(reopened.claim("another", 1000, Settings()), "writer_active")
        with self.assertRaises(ValueError):
            reopened.reconcile("interrupted", 1000)

    def test_separate_processes_share_writer_and_attempt_admission(self):
        journal = Journal.provision(self.path, "simulated", SCOPE)
        settings = Settings()
        journal.claim("previous", 10, settings)
        journal.begin_attempt("previous", 10)
        journal.finish("previous", 10, "recovered", "fixture")
        script = """
import sys
from recovery.journal import Journal
from recovery.safeguards import Settings
journal = Journal(sys.argv[1], 'simulated', sys.argv[2], sys.argv[3])
name = sys.argv[4]
assert input() == 'claim'
reason = journal.claim(name, 80, Settings())
if reason is None:
    journal.begin_attempt(name, 80)
    journal.finish(name, 80, 'recovered', 'fixture')
print(reason or 'admitted')
"""
        with subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(self.path), SCOPE, journal.identity, "first"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as first, subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(self.path), SCOPE, journal.identity, "second"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as second:
            for process in (first, second):
                process.stdin.write("claim\n")
                process.stdin.flush()
            decisions = [process.communicate(timeout=15)[0].strip() for process in (first, second)]
            self.assertEqual([first.returncode, second.returncode], [0, 0])
        self.assertEqual(decisions.count("admitted"), 1, decisions)
        self.assertIn(next(result for result in decisions if result != "admitted"),
                      ("writer_active", "cooldown", "attempt_limit"))
        with journal.transaction(write=False) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone(), (2,))
        self.assertEqual(journal.claim("next", 150, settings), "attempt_limit")
