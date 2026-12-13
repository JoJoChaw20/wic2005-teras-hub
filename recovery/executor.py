"""Coordinate guarded recovery through the C4 interface."""

import sqlite3
import threading
import time
import uuid

from .detector import monitoring_issue
from .models import Plan, Outcome, ProbeIdentity, RECOVERY_SCOPE
from .safeguards import FailureStreak, failure_tail, mode_issue
from .verifier import verify


ALERT_REFUSALS = {
    "monitoring_stale", "monitoring_unavailable", "network_unhealthy", "service_unknown",
    "unexpected_policy", "port_8081_unverified", "tenant_isolation_unverified",
    "c4_state_invalid", "c4_unhealthy", "c4_read_failed", "journal_unavailable",
    "unexpected_plan", "operation_timeout", "mode_switches_unavailable",
    "monitoring_history_unavailable", "monitoring_history_invalid", "monitoring_identity_mismatch",
    "policy_evidence_invalid", "port_evidence_invalid", "isolation_evidence_invalid",
}
JOURNAL_ERRORS = (sqlite3.Error, OSError, RuntimeError, ValueError)


class RecoveryEngine:
    def __init__(self, detector, settings, monitoring, adapter, modes, journal, log,
                 wall=time.time, monotonic=time.monotonic, notify=None):
        if {detector.mode, monitoring.environment, adapter.environment, journal.environment, log.environment} != {"simulated"}:
            raise ValueError("recovery inputs must all have the same environment: simulated")
        identity = monitoring.identity
        if (type(identity) is not ProbeIdentity or identity.environment != "simulated"
                or (identity.source, identity.tenant, identity.target, identity.port) != ("a1", "startup", "a2", 8080)
                or journal.scope != RECOVERY_SCOPE or not identity.address):
            raise ValueError("recovery requires the approved A1 to A2 probe and journal scope")
        if adapter.evidence_source != "simulated-c4":
            raise ValueError("recovery requires simulated C4 evidence")
        self.identity = identity
        self.evidence_source = adapter.evidence_source
        self.detector = detector
        self.settings = settings
        self.monitoring = monitoring
        self.adapter = adapter
        self.modes = modes
        self.journal = journal
        self.log = log
        self.notify = log.alert if notify is None else notify
        self.wall = wall
        self.monotonic = monotonic
        self.streak = FailureStreak()
        self.poll_lock = threading.Lock()

    def call(self, operation, *args, deadline):
        if self.monotonic() >= deadline:
            raise TimeoutError
        result = operation(*args, deadline)
        if self.monotonic() >= deadline:
            raise TimeoutError
        return result

    def mode_issue(self):
        try:
            return mode_issue(self.modes())
        except (ValueError, OSError):
            return "mode_switches_unavailable"

    def read_monitoring(self, deadline):
        try:
            data = self.call(self.monitoring.read, deadline=deadline)
        except Exception:
            return None, "monitoring_unavailable"
        return data, monitoring_issue(data, self.detector.mode, self.wall(), self.settings.max_sample_age, self.identity)

    def tick(self):
        operation_id = uuid.uuid4().hex
        if not self.poll_lock.acquire(blocking=False):
            return self.report(operation_id, "refused", "writer_active")
        try:
            return self.evaluate(operation_id)
        except JOURNAL_ERRORS:
            return self.refuse(operation_id, "journal_unavailable")
        finally:
            self.poll_lock.release()

    def run(self, stop):
        """Poll until the caller requests a stop or the recovery journal halts."""
        self.startup()
        while not stop.is_set():
            started = self.monotonic()
            outcome = self.tick()
            if outcome.status == "halted" or outcome.reason == "recovery_halted":
                return outcome
            stop.wait(max(0, self.settings.check_interval - (self.monotonic() - started)))

    def audit(self, operation_id, status, reason):
        try:
            self.log.audit(operation_id, status, reason)
        except Exception:
            # Durable terminal state is independent of the audit file.
            pass

    def deliver(self, operation_id, reason):
        try:
            if self.notify(operation_id, reason) is not False:
                self.journal.mark_delivered(operation_id)
        except Exception:
            # Any unacknowledged notification remains pending for retry.
            pass

    def startup(self):
        state = self.journal.state()
        pending = self.journal.pending()
        if state["active"]:
            self.audit(state["active"], "unresolved", "interrupted_operation")
        for operation_id, reason in pending:
            self.audit(operation_id, "pending_alert", reason)
            self.deliver(operation_id, reason)
        return state, pending

    def report(self, operation_id, status, reason, *, durable=False):
        self.audit(operation_id, status, reason)
        if status == "halted" or reason in ALERT_REFUSALS:
            if durable:
                self.deliver(operation_id, reason)
            else:
                try:
                    self.notify(operation_id, reason)
                except Exception:
                    pass
        return Outcome(status, reason, operation_id)

    def refuse(self, operation_id, reason):
        self.streak.reset()
        return self.report(operation_id, "refused", reason)

    def evaluate(self, operation_id):
        started = self.monotonic()
        journal_state = self.journal.state()
        if journal_state["halted"]:
            return self.refuse(operation_id, "recovery_halted")
        if journal_state["active"]:
            return self.refuse(operation_id, "writer_active")
        issue = self.mode_issue()
        if issue:
            return self.refuse(operation_id, issue)
        deadline = started + self.settings.operation_timeout
        data, issue = self.read_monitoring(deadline)
        if issue:
            return self.refuse(operation_id, issue)
        try:
            state = self.call(self.adapter.read, deadline=deadline)
        except Exception:
            return self.refuse(operation_id, "c4_read_failed")
        decision = self.inspect(data, state)
        if not decision.changes:
            if decision.reason == "unexpected_policy":
                self.streak.reset()
                self.journal.latch(operation_id, self.wall(), decision.reason)
                return self.report(operation_id, "halted", decision.reason, durable=True)
            return self.refuse(operation_id, decision.reason)
        try:
            tail = failure_tail(data, self.wall(), self.settings)
            ready = self.streak.observe(tail, data.tcp_history[-1], decision.revision, started, self.settings)
        except ValueError as error:
            return self.refuse(operation_id, str(error))
        if not ready:
            return self.report(operation_id, "waiting", "awaiting_distinct_failures")
        issue = self.journal.claim(operation_id, self.wall(), self.settings)
        if issue:
            return self.refuse(operation_id, issue)
        samples = self.streak.counted
        self.streak.reset()
        return self.execute(operation_id, decision, samples, deadline)

    def inspect(self, data, state):
        return self.detector.inspect(data, state, self.wall(), self.identity, self.evidence_source)

    def execute(self, operation_id, decision, samples, deadline):
        submitted = False
        status, reason = "refused", "c4_preflight_failed"
        try:
            self.log.audit(operation_id, "eligible", "approved_policy_drift")
            plan = self.prepare(operation_id, decision, samples, deadline)
            if isinstance(plan, str):
                reason = plan
            else:
                self.journal.begin_attempt(operation_id, self.wall())
                observation = self.revalidate(decision, plan, samples, deadline)
                if isinstance(observation, str):
                    issue = observation
                elif not self.journal.can_apply(operation_id):
                    issue = "recovery_halted"
                else:
                    issue = self.mode_issue() or self.snapshot_issue(decision, samples, *observation)
                if issue:
                    reason = issue
                else:
                    if self.monotonic() >= deadline:
                        raise TimeoutError
                    submitted = True
                    status, reason = "halted", "apply_failed"
                if submitted and self.call(self.adapter.apply, plan, operation_id, deadline=deadline) is True:
                    after = self.wall()
                    self.audit(operation_id, "applied", "c4_acknowledged")
                    reason = "verification_failed"
                    result = self.call(self.adapter.verify, operation_id, after, deadline=deadline)
                    data, issue = self.read_monitoring(deadline)
                    issue = issue or verify(result, data, self.detector.baseline, operation_id, self.identity,
                                            self.evidence_source, after, self.wall(), self.settings.max_sample_age)
                    if issue:
                        reason = issue
                    else:
                        status, reason = "recovered", "post_change_verified"
        except TimeoutError:
            reason = "operation_timeout"
        except Exception:
            # Raw adapter errors can contain credentials or transport details.
            pass
        if reason == "unexpected_policy":
            status = "halted"
        try:
            self.journal.finish(operation_id, self.wall(), status, reason,
                                notify=status == "halted" or reason in ALERT_REFUSALS, cancelled=not submitted)
        except JOURNAL_ERRORS:
            # An unresolved durable claim continues to deny new writers.
            return self.report(operation_id, "halted", "journal_unavailable")
        return self.report(operation_id, status, reason, durable=True)

    def prepare(self, operation_id, decision, samples, deadline):
        if self.call(self.adapter.check, decision.changes, decision.revision, deadline=deadline) is not True:
            return "c4_check_rejected"
        plan = self.call(self.adapter.plan, decision.changes, decision.revision, deadline=deadline)
        observation = self.revalidate(decision, plan, samples, deadline)
        if isinstance(observation, str):
            return observation
        self.log.audit(operation_id, "pre_change_verified", "exact_plan_and_policy")
        return plan

    def revalidate(self, decision, plan, samples, deadline):
        if (type(plan) is not Plan or plan.revision != decision.revision or plan.changes != decision.changes
                or type(plan.approval_id) is not str or not plan.approval_id):
            return "unexpected_plan"
        data, issue = self.read_monitoring(deadline)
        if issue:
            return issue
        state = self.call(self.adapter.read, deadline=deadline)
        return self.snapshot_issue(decision, samples, data, state) or (data, state)

    def snapshot_issue(self, decision, samples, data, state):
        confirmed = self.inspect(data, state)
        if confirmed != decision:
            return confirmed.reason if not confirmed.changes else "policy_revision_changed"
        try:
            tail = failure_tail(data, self.wall(), self.settings)
        except ValueError as error:
            return str(error)
        if any(sample not in tail for sample in samples):
            return "monitoring_history_changed"
        return None
