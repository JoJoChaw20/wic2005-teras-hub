"""Protected C4 recovery against fake devices and a real durable store."""

import http.client
import json
import secrets
import shutil
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from automation.c4.auth import PrincipalAuth
from automation.c4.engine import Rejected
from automation.c4.protected_recovery import OPERATION, ProtectedRecovery
from automation.c4.recovery_store import RecoveryStore
from automation.c4.service import Audit, ChangeServer
from monitoring.live_history import MAX_AGE_NS, publish_snapshot
from monitoring.live_probe import Result, clock_sample
from monitoring.live_share import RESEARCH_SESSION_FILE, RESEARCH_STATUS_FILE
from monitoring.research_history import RESEARCH_PROBES, SCHEMA_VERSION as RESEARCH_SCHEMA_VERSION
from monitoring.research_probe import encode as encode_research
from recovery.c4_adapter import OutcomeUnknown, ProtectedC4
from recovery.models import RecoveryTrafficProof
from test_c4_engine import make_engine


class ControlledMutation:
    def __init__(self, driver, desired):
        self.driver, self.entries = driver, desired.entries
        names = {name: name for entry in self.entries for name in (entry.ingress, entry.egress)}
        self.full = set(driver.render(self.entries, names))
        self.reduced = set(driver.render(self.entries, names, omit_rule=10))
        self.rule, = self.full - self.reduced

    def restore_rule10(self, entry, deadline):
        if entry.rule != 10 or time.monotonic_ns() >= deadline:
            raise TimeoutError
        self.driver._record("flows", "l1", ["fixture-add-one"])
        self.driver.dev["l1"]["flows"]["br-policy"].add(self.rule)

    def traffic_proof(self, revision, after, deadline):
        return RecoveryTrafficProof(revision["lab_generation"], revision["observed_fingerprint"],
                                    after + 1, after + 2, True, True, True, True, True, True)


@unittest.skipUnless(shutil.which("yanglint"), "C1 validation needs yanglint")
class ProtectedRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.legacy = self.root / "modes.json"
        self.modes = self.root / "protected-modes.json"
        self.legacy.write_text('{"maintenance":false,"experiment":false}', encoding="utf-8")
        self.flags = dict(recovery_enabled=True, manual_change=False, halted=False)
        self.modes.write_text(json.dumps(self.flags), encoding="utf-8")
        self.engine, self.driver = make_engine(modes=self.legacy)
        self.engine.apply(self.engine.plan("baseline")["id"])
        intent, _, c2 = self.engine.check_intent("baseline")
        self.fixture = ControlledMutation(self.driver, self.engine.desired(intent, c2))
        self.flows = self.driver.dev["l1"]["flows"]["br-policy"]
        self.flows.remove(self.fixture.rule)
        self.writes = len(self.driver.writes)
        self.ledger = RecoveryStore(self.root)
        self.addCleanup(self.close_store)
        self.audit = Audit(self.root / "audit.jsonl")
        self.contract = ProtectedRecovery(self.engine, self.ledger, self.audit, fixture=self.fixture)

    def close_store(self):
        if self.contract.ledger is not None:
            self.contract.ledger.close()
            self.contract.ledger = None

    def payload(self, state=None):
        state = state or self.contract.state()
        return {key: state[key] for key in ("lab_generation", "ticket", "intent_fingerprint", "observed_fingerprint")} | {
            "operation": OPERATION, "operation_id": uuid.uuid4().hex, "budget_ms": "20000"}

    def refused(self, reason, request=None):
        reply = self.contract.submit(request or self.payload())
        self.assertEqual((reply["status"], reply["reason"], reply["writes"]), ("rejected", reason, 0))
        self.assertEqual(len(self.driver.writes), self.writes)
        return reply

    def test_exact_scope_and_correlation(self):
        self.assertEqual(self.contract.state()["scope"], "exact_missing_rule_10")
        request = self.payload()
        record = self.contract.submit(request)
        self.assertEqual((record["status"], record["writes"]), ("verified", 1))
        self.assertTrue(record["verification"]["configuration"]["exact_rule_11"])
        self.assertTrue(record["verification"]["traffic"]["ipv4_8081_a2_positive_control"])
        self.assertEqual(self.flows, self.fixture.full)
        self.assertEqual(self.contract.lookup(request["operation_id"]), record)
        self.assertEqual(self.contract.submit(request), record)
        with self.assertRaisesRegex(Rejected, "correlation_conflict"):
            self.contract.submit(dict(request, budget_ms="19000"))
        self.assertEqual(len(self.driver.writes), self.writes + 1)

    def test_ineligible_deltas(self):
        original = set(self.flows)
        reply = next(line for line in original if "cookie=0xc300000b0000," in line)
        ipv6 = next(line for line in original if "cookie=0xc30000140000," in line)
        for before in (
                original - {reply},
                (original - {reply}) | {reply.replace("priority=", "hard_timeout=10,priority=")},
                original | {self.fixture.rule.replace("tp_dst=8080", "tp_dst=8081")},
                original - {ipv6}, original | {"foreign-flow"}):
            with self.subTest(table_delta=len(before) - len(original)):
                self.flows.clear()
                self.flows.update(before)
                self.refused("recovery_scope")
        self.flows.clear()
        self.flows.update(original)
        vlan = self.driver.dev["l1"]["ports"]["eth3"]
        vlan["tag"] = 99
        self.refused("recovery_scope")

    def test_ambiguous_and_stale_readback(self):
        request = self.payload()
        self.flows.add(self.fixture.rule)
        self.refused("stale_readback", request)
        self.flows.remove(self.fixture.rule)
        request = self.payload()
        original = self.driver.flows_get
        with patch.object(self.driver, "flows_get", wraps=original) as get:

            def mismatch(*args, **kwargs):
                result = original(*args, **kwargs)
                if kwargs.get("omit_rule"):
                    result["table"] = ["different"]
                return result

            # Mock only the reduced view; it cannot match the same actual table.
            get.side_effect = mismatch
            self.refused("stale_readback", request)

    def test_modes_and_disabled_adapter(self):
        self.contract.fixture = None
        self.refused("recovery_disabled")
        self.contract.fixture = self.fixture
        self.modes.unlink()
        self.refused("mode_unavailable")
        self.modes.write_text('{"recovery_enabled":true,"recovery_enabled":false}', encoding="utf-8")
        self.refused("mode_unavailable")
        for flag in ("manual_change", "halted"):
            self.modes.write_text(json.dumps(self.flags | {flag: True}), encoding="utf-8")
            self.refused(flag)
        self.modes.write_text(json.dumps(self.flags), encoding="utf-8")
        for flag in ("maintenance", "experiment"):
            self.legacy.write_text(json.dumps(dict(maintenance=False, experiment=False) | {flag: True}),
                                   encoding="utf-8")
            self.refused(flag)

    def test_research_interlock_distinguishes_fresh_down_from_stale_unknown(self):
        worker_generation = uuid.uuid4().hex
        share = self.root / "research"
        share.mkdir()
        research_path = share / RESEARCH_STATUS_FILE
        worker = type("Worker", (), {"pid": 111})()
        research = type("Research", (), {"path": research_path,
                                           "worker_generation": worker_generation,
                                           "worker": worker})()
        self.contract.monitor = type("Monitor", (), {"research": research, "share": None})()
        revision = {"lab_generation": self.engine.lab_generation}
        ids = {"lab_generation": self.engine.lab_generation, "worker_generation": worker_generation}

        def publish(*, age_seconds=0, failed_family=None):
            now = clock_sample()
            history = []
            for sequence, probe in enumerate(RESEARCH_PROBES, 1):
                started = tuple(value - age_seconds * 1_000_000_000 - 2_000_000
                                + (sequence - 1) * 500_000 for value in now)
                completed = (started[0] + 250_000, started[1] + 250_000)
                result = (Result("timeout", connected=False)
                          if probe["family"] == failed_family
                          else Result("success", identity="b2", connected=True))
                history.append(json.loads(encode_research(
                    probe["family"], result, sequence, **ids, started=started, completed=completed)))
            publish_snapshot(share / RESEARCH_SESSION_FILE, ids)
            publish_snapshot(research_path, {
                "schema_version": RESEARCH_SCHEMA_VERSION, "status": "running", "reason": None,
                **ids, "worker_pid": worker.pid, "worker_returncode": None,
                "last_sequence": len(history),
                "expires_monotonic_ns": min(row["completed_monotonic_ns"] for row in history) + MAX_AGE_NS,
                "history": history,
            })

        publish()
        self.assertEqual(self.contract._research_summary(revision)["health"], "up")
        publish(failed_family=4)
        down = self.contract._research_summary(revision)
        self.assertEqual((down["status"], down["health"]), ("fresh", "down"))
        publish(age_seconds=25)
        stale = self.contract._research_summary(revision)
        self.assertEqual((stale["status"], stale["health"]), ("unavailable", "unknown"))

    def test_research_health_is_rechecked_after_durable_admission(self):
        self.contract.guarded = True
        self.modes.chmod(0o600)
        revision, entry = self.contract._inspect()
        ticket = uuid.uuid4().hex
        self.contract.tickets[ticket] = (revision, time.monotonic_ns())
        data = {"ticket": ticket}
        end = time.monotonic_ns() + 20_000_000_000
        for research in (
            {"status": "fresh", "health": "down"},
            {"status": "unavailable", "health": "unknown"},
        ):
            with self.subTest(research=research):
                with (patch.object(self.contract, "_research_summary", return_value=research),
                      patch.object(self.contract, "_require_live_evidence") as live_evidence,
                      patch.object(self.contract, "_controls_fresh", return_value=True)):
                    with self.assertRaisesRegex(Rejected, "research_service_not_healthy"):
                        self.contract._admission_after_record(data, end, entry)
                live_evidence.assert_not_called()
                self.assertEqual(len(self.driver.writes), self.writes)

    def test_deadline_and_writer_contention(self):
        request = dict(self.payload(), budget_ms="1")
        self.refused("deadline_insufficient", request)
        request = self.payload()
        with self.engine.coherent():
            with self.assertRaisesRegex(Rejected, "writer_busy"):
                self.contract.state()
            with self.assertRaisesRegex(Rejected, "writer_busy"):
                self.contract.submit(request)
            with self.assertRaisesRegex(Rejected, "writer_busy"):
                self.engine.state()
        self.assertEqual(len(self.driver.writes), self.writes)

    def test_admission_audit_failure_and_failed_journal_produce_zero_writes(self):
        with patch.object(self.audit, "record", side_effect=OSError):
            self.refused("admission_unavailable")
        with patch.object(self.ledger, "insert", side_effect=OSError):
            with self.assertRaisesRegex(Rejected, "journal_unavailable"):
                self.contract.submit(self.payload())
        self.assertEqual(len(self.driver.writes), self.writes)

    def test_stale_post_operation_observations_halt(self):
        proof = self.fixture.traffic_proof

        def stale(revision, after, deadline):
            return replace(proof(revision, after, deadline), started_monotonic_ns=after - 2,
                           completed_monotonic_ns=after - 1)

        with patch.object(self.fixture, "traffic_proof", side_effect=stale):
            record = self.contract.submit(self.payload())
        self.assertEqual((record["status"], record["reason"]), ("failed", "traffic_unverified"))
        self.assertIsNone(record["verification"]["traffic"])
        request = self.payload()
        self.assertEqual(self.contract.submit(request)["reason"], "recovery_halted")
        self.assertEqual(len(self.driver.writes), self.writes + 1)

    def test_failure_after_execution_and_store_restart(self):
        payload = self.payload()
        transition = self.ledger.transition

        def fail_final(record, previous):
            if previous == "executing":
                raise OSError
            transition(record, previous)

        with patch.object(self.ledger, "transition", side_effect=fail_final):
            with self.assertRaisesRegex(Rejected, "operation_uncertain"):
                self.contract.submit(payload)
        self.assertEqual(self.contract.lookup(payload["operation_id"])["status"], "uncertain")
        self.close_store()
        self.contract.ledger = RecoveryStore(self.root)
        self.assertEqual(self.contract.submit(payload)["status"], "uncertain")
        self.assertEqual(self.contract.submit(self.payload())["reason"], "recovery_halted")
        self.assertEqual(len(self.driver.writes), self.writes + 1)

    def test_restart_distinguishes_admitted_and_executing(self):
        for stage in ("admitted", "executing"):
            self.ledger.insert(stage, {"operation_id": stage, "status": stage})
        with self.assertRaises(OSError):
            RecoveryStore(self.root)
        self.close_store()
        self.contract.ledger = RecoveryStore(self.root)
        self.assertEqual((self.contract.lookup("admitted")["status"], self.contract.lookup("executing")["status"]),
                         ("interrupted", "uncertain"))
        self.assertEqual(self.contract.submit(self.payload())["reason"], "recovery_halted")

    def test_http_roles_and_lost_response_recovery(self):
        operator, recovery = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with ChangeServer("127.0.0.1", 0, PrincipalAuth(operator, recovery), self.engine, self.audit,
                          recovery=self.contract) as service:
            thread = threading.Thread(target=service.serve_forever, daemon=True)
            thread.start()
            try:
                def status(token, method, path, data=None):
                    with closing(http.client.HTTPConnection("127.0.0.1", service.server_port)) as conn:
                        conn.request(method, path, json.dumps(data) if data is not None else None,
                                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
                        response = conn.getresponse()
                        result = json.loads(response.read())
                        return response.status, result

                self.assertEqual(status(operator, "GET", "/recovery/state")[0], 403)
                self.assertEqual(status(recovery, "POST", "/plan", {"intent": "baseline"})[0], 403)
                self.assertEqual(status(recovery, "POST", "/apply", {"plan_id": "plan-000000000000"})[0], 403)
                self.assertEqual(status(recovery, "POST", "/recovery/operations",
                                        dict(self.payload(), origin="operator"))[0], 400)
                client = ProtectedC4(recovery, port=service.server_port)
                deadline = time.monotonic() + 20
                request = client.prepare(client.read(deadline), uuid.uuid4().hex, deadline)
                send = client._request

                def lose(method, path, deadline, data=None):
                    send(method, path, deadline, data)
                    raise TimeoutError

                with patch.object(client, "_request", side_effect=lose):
                    with self.assertRaises(OutcomeUnknown) as ctx:
                        client.submit(request, deadline)
                self.assertEqual(ctx.exception.operation_id, request.operation_id)
                record = client.lookup(request.operation_id, time.monotonic() + 5)
                self.assertEqual(record["status"], "verified")
                self.assertTrue(client.verification(record)["traffic"]["tenant_isolation"])
                self.assertEqual(status(operator, "GET", "/recovery/operations/" + request.operation_id)[0], 403)
                self.assertEqual(len(self.driver.writes), self.writes + 1)
            finally:
                service.shutdown()
                thread.join()
