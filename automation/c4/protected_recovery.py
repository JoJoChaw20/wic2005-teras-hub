"""Recovery-only use of the C4 writer lock, compiler and managed readback."""

import json
import os
import re
import sqlite3
import stat
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from automation.c4 import model
from automation.c4.auth import RECOVERY
from automation.c4.engine import Rejected
from monitoring.live_history import MAX_SNAPSHOT_BYTES, load_snapshot, validate_history
from monitoring.live_share import READER_GID
from recovery.models import FORWARD, REPLY, Rule
from recovery.safeguards import attempt_issue, load_settings
from recovery.verifier import protected_traffic_verified
from security.service import unique_fields

OPERATION = "restore_ipv4_forward_rule_10"
ID = re.compile(r"[0-9a-f]{32}")
TOKEN_AGE_NS = 15_000_000_000
MIN_WRITE_NS = 2_000_000_000
REQUEST_FIELDS = {"operation", "operation_id", "lab_generation", "ticket", "intent_fingerprint",
                  "observed_fingerprint", "budget_ms"}
STORE_ERRORS = (OSError, ValueError, sqlite3.Error)
LEGACY_MODES = {"maintenance", "experiment"}
PROTECTED_MODES = {"recovery_enabled", "manual_change", "halted"}


def read_modes(path, fields):
    if path is None:
        raise ValueError
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError
        data = file.read(4097)
    if len(data) > 4096:
        raise ValueError
    result = json.loads(data, object_pairs_hook=unique_fields)
    if type(result) is not dict or set(result) != fields or any(type(value) is not bool for value in result.values()):
        raise ValueError
    return result


class ProtectedRecovery:
    def __init__(self, engine, ledger, audit, *, fixture=None, mode_path=None):
        self.engine, self.ledger, self.audit = engine, ledger, audit
        # The real ChangeServer never supplies a mutation fixture.
        self.fixture = fixture
        self.mode_path = (Path(mode_path) if mode_path is not None else
                          engine.modes_file.with_name("protected-modes.json") if engine.modes_file else None)
        self.tickets = OrderedDict()
        self.halted = False
        self.uncertain_operation = None
        self.monitor = None

    def mode_reason(self, *, observation_only=False):
        try:
            modes = read_modes(self.engine.modes_file, LEGACY_MODES)
            protected = read_modes(self.mode_path, PROTECTED_MODES)
        except (OSError, ValueError, RecursionError):
            return "mode_unavailable"
        for name in ("maintenance", "experiment"):
            if modes[name]:
                return name
        for name in ("manual_change", "halted"):
            if protected[name]:
                return name
        if not observation_only and (not protected["recovery_enabled"] or self.fixture is None):
            return "recovery_disabled"
        return None

    def observation_safety(self):
        reason = self.mode_reason(observation_only=True)
        if reason:
            return reason
        if self.halted or self.ledger is not None and self.ledger.blocked():
            return "recovery_halted"
        if self.ledger is None:
            return "journal_unavailable"
        settings = load_settings(self.engine.modes_file.with_name("recovery.json"))
        now = time.time_ns()
        latest, count = self.ledger.attempts(now - int(settings.attempt_window * 1e9))
        return attempt_issue(now / 1e9, latest / 1e9 if latest is not None else None, count, settings)

    def _inspect(self):
        engine = self.engine
        active = engine.active_intent
        if not active or active[0] != "baseline":
            raise Rejected("unapproved_intent")
        start = time.monotonic_ns()
        intent, digest, c2 = engine.check_intent(active[0])
        if active != ("baseline", digest):
            raise Rejected("stale_intent")
        rules = {Rule.from_mapping(rule) for rule in intent["policy"]["rules"]}
        if not {FORWARD, REPLY} <= rules:
            raise Rejected("unapproved_rules")
        desired = engine.desired(intent, c2)
        forward = [entry for entry in desired.entries if entry.rule == 10]
        if len(forward) != 1 or len([entry for entry in desired.entries if entry.rule == 11]) != 1:
            raise Rejected("ambiguous_compiled_rule")
        observed = engine.observe(desired)
        delta = model.delta(desired, observed)
        scope = "in_sync"
        if delta:
            scope = "outside_scope"
            policy_id = model.rid(desired.stage_leaf, "flows", model.POLICY_BRIDGE)
            if len(delta) == 1 and delta[0]["id"] == policy_id:
                flow = observed[policy_id]
                if len(flow["missing"]) == 1 and flow["extra"] == []:
                    reduced = engine.driver.flows_get(desired.stage_leaf, model.POLICY_BRIDGE,
                                                      desired.entries, omit_rule=10)
                    if reduced == {"missing": [], "extra": [], "table": flow["table"]}:
                        scope = "exact_missing_rule_10"
        if engine.observe(desired) != observed or time.monotonic_ns() - start >= TOKEN_AGE_NS:
            raise Rejected("readback_unstable")
        return {"lab_generation": engine.lab_generation, "intent_fingerprint": digest,
                "observed_fingerprint": engine.observed_fingerprint(observed),
                "scope": scope}, forward[0]

    def _monitor_summary(self, revision):
        monitor = self.monitor
        if monitor is None:
            return {"status": "unavailable"}
        try:
            args = {"lab_generation": revision["lab_generation"], "worker_generation": monitor.worker_generation}
            report = load_snapshot(monitor.path, shared_gid=READER_GID if monitor.share else None,
                                   max_bytes=MAX_SNAPSHOT_BYTES)
            history = validate_history(report, **args)
            if not history.observations or any(o["started_monotonic_ns"] <= self.engine.last_write_ns
                                               for o in history.observations):
                return {"status": "unavailable"}
            return {"status": "fresh", "lab_generation": args["lab_generation"],
                    "worker_generation": args["worker_generation"], "last_sequence": history.last_sequence,
                    "revision_attested": False,
                    "observations": [{key: row[key] for key in ("probe", "outcome", "connected", "identity",
                                      "completed_unix_ns")} for row in history.observations]}
        except (OSError, ValueError):
            return {"status": "unavailable"}

    def state(self):
        with self.engine.coherent():
            started = time.monotonic_ns()
            revision, _ = self._inspect()
            completed = time.monotonic_ns()
            ticket = uuid.uuid4().hex
            at_ns = time.monotonic_ns()
            self.tickets[ticket] = (revision, at_ns)
            if len(self.tickets) > 64:
                self.tickets.popitem(last=False)
            reason = self.mode_reason()
            if self.halted or self.ledger is None:
                reason = "recovery_halted" if self.halted else "journal_unavailable"
            elif self.ledger.blocked():
                reason = "recovery_halted"
            safety = None
            if self.monitor is not None:
                try:
                    safety = self.observation_safety()
                except STORE_ERRORS:
                    safety = "safety_state_unavailable"
            return {**revision, "ticket": ticket, "observed_at_unix_ns": time.time_ns(),
                    "admission_enabled": reason is None, "admission_reason": reason,
                    "observation_safety": safety,
                    "readback": {"started_monotonic_ns": started, "completed_monotonic_ns": completed,
                                 "last_write_monotonic_ns": self.engine.last_write_ns,
                                 "worker_generation": self.monitor.worker_generation if self.monitor else None},
                    "monitoring": self._monitor_summary(revision)}

    def lookup(self, operation):
        entry = self._lookup(operation)
        if entry is None:
            raise Rejected("not_found", status=404)
        return entry[1]

    def _lookup(self, operation):
        if self.ledger is None:
            raise Rejected("journal_unavailable", status=503)
        try:
            entry = self.ledger.lookup(operation)
            if entry and operation == self.uncertain_operation and entry[1]["status"] == "executing":
                return entry[0], dict(entry[1], status="uncertain", reason="journal_unavailable", writes=None)
            return entry
        except STORE_ERRORS:
            raise Rejected("journal_unavailable", status=503) from None

    def submit(self, data):
        if (data.keys() != REQUEST_FIELDS or data["operation"] != OPERATION
                or any(not ID.fullmatch(data[key]) for key in ("operation_id", "ticket", "lab_generation"))
                or any(not re.fullmatch(r"[0-9a-f]{64}", data[key])
                       for key in ("intent_fingerprint", "observed_fingerprint"))
                or not re.fullmatch(r"[0-9]{1,5}", data["budget_ms"])
                or not 1 <= int(data["budget_ms"]) <= 20000):
            raise Rejected("invalid_recovery_request", status=400)
        operation = data["operation_id"]
        digest = model.sha256(data)
        end = time.monotonic_ns() + int(data["budget_ms"]) * 1_000_000
        existing = self._lookup(operation)
        if existing:
            return self._same_request(existing, digest)
        with self.engine.coherent():
            existing = self._lookup(operation)
            if existing:
                return self._same_request(existing, digest)
            return self._submit_locked(data, digest, end)

    @staticmethod
    def _same_request(existing, digest):
        if existing[0] != digest:
            raise Rejected("correlation_conflict")
        return existing[1]

    def _admission(self, data, end):
        if self.halted or self.ledger.blocked():
            raise Rejected("recovery_halted")
        reason = self.mode_reason()
        if reason:
            raise Rejected(reason)
        ticket = self.tickets.get(data["ticket"])
        if ticket is None:
            raise Rejected("stale_readback")
        revision, entry = self._inspect()
        keys = ("lab_generation", "intent_fingerprint", "observed_fingerprint")
        if (ticket[0] != revision or any(data[key] != revision[key] for key in keys)
                or time.monotonic_ns() - ticket[1] >= TOKEN_AGE_NS):
            raise Rejected("stale_readback")
        if revision["scope"] != "exact_missing_rule_10":
            raise Rejected("recovery_scope")
        if end - time.monotonic_ns() < MIN_WRITE_NS:
            raise Rejected("deadline_insufficient")
        return entry

    def _submit_locked(self, data, digest, end):
        record = {key: data[key] for key in ("operation_id", "operation", "lab_generation",
                                            "intent_fingerprint", "observed_fingerprint")}
        record.update(principal=RECOVERY, received_at_unix_ns=time.time_ns(), writes=0,
                      verification=None, status="rejected", reason=None)
        try:
            entry = self._admission(data, end)
        except Rejected as error:
            record["reason"] = error.code
            return self._store_record(digest, record)
        except Exception:
            record["reason"] = "preflight_unavailable"
            return self._store_record(digest, record)
        record["status"] = "admitted"
        record["admitted_at_unix_ns"] = time.time_ns()
        self._store_record(digest, record)
        try:
            self.audit.record("c4_recovery_admitted", durable=True, principal=RECOVERY,
                              operation=record["operation_id"])
            self._admission_after_record(data, end, entry)
        except Rejected as error:
            record.update(status="rejected", reason=error.code)
            return self._transition(record, "admitted")
        except Exception:
            record.update(status="rejected", reason="admission_unavailable")
            return self._transition(record, "admitted")
        record["status"] = "executing"
        record["execution_started_at_unix_ns"] = time.time_ns()
        self._transition(record, "admitted")
        return self._execute(record, entry, end)

    def _admission_after_record(self, data, end, entry):
        revision, compiled = self._inspect()
        reason = self.mode_reason()
        if reason:
            raise Rejected(reason)
        if (compiled != entry or revision["scope"] != "exact_missing_rule_10"
                or self.tickets[data["ticket"]][0] != revision
                or time.monotonic_ns() - self.tickets[data["ticket"]][1] >= TOKEN_AGE_NS):
            raise Rejected("stale_readback")
        if end - time.monotonic_ns() < MIN_WRITE_NS:
            raise Rejected("deadline_insufficient")
        self.tickets.pop(data["ticket"])

    def _execute(self, record, entry, end):
        before = len(self.engine.driver.writes)
        reason = self.mode_reason()
        if reason or time.monotonic_ns() >= end:
            record.update(status="rejected", reason=reason or "deadline_insufficient")
            return self._transition(record, "executing")
        try:
            self.fixture.restore_rule10(entry, end)
            after_write = time.monotonic_ns()
            record["mutation_returned_monotonic_ns"] = after_write
            revision, _ = self._inspect()
            in_sync = revision["scope"] == "in_sync"
            record["verification"] = {"configuration": {"in_sync": in_sync, "exact_rule_10": in_sync,
                                                        "exact_rule_11": in_sync,
                                                        "observed_fingerprint": revision["observed_fingerprint"]},
                                      "traffic": None}
            if revision["scope"] != "in_sync" or len(self.engine.driver.writes) - before != 1:
                record.update(status="failed", reason="configuration_unverified")
            else:
                proof = self.fixture.traffic_proof(revision, after_write, end)
                checked, _ = self._inspect()
                observed_at = time.monotonic_ns()
                valid = (checked == revision and observed_at <= end
                         and protected_traffic_verified(proof, revision, after_write, observed_at))
                if valid:
                    record["verification"]["traffic"] = vars(proof)
                    record.update(status="verified", reason=None)
                else:
                    record.update(status="failed", reason="traffic_unverified")
        except Exception:
            record.update(status="uncertain", reason="execution_outcome_unknown")
        record["writes"] = len(self.engine.driver.writes) - before
        if record["writes"]:
            self.engine.last_write_ns = time.monotonic_ns()
        if record["status"] in ("failed", "uncertain"):
            self.halted = True
        record["completed_at_unix_ns"] = time.time_ns()
        record["completed_monotonic_ns"] = time.monotonic_ns()
        return self._transition(record, "executing")

    def _store_record(self, digest, record):
        try:
            self.ledger.insert(digest, record)
        except STORE_ERRORS:
            raise Rejected("journal_unavailable", status=503) from None
        return record

    def _transition(self, record, previous):
        try:
            self.ledger.transition(record, previous)
        except STORE_ERRORS:
            self.halted = True
            if previous == "executing":
                self.uncertain_operation = record["operation_id"]
            raise Rejected("journal_unavailable" if previous == "admitted" else "operation_uncertain",
                           status=503) from None
        return record
