"""C4 adapter contracts for the simulator and the protected loopback API."""

import http.client
import json
import re
import time
from dataclasses import asdict, dataclass, replace
from typing import Protocol
from uuid import uuid4

from .models import (Change, Evidence, FORWARD, ISOLATION_CONTEXT, NetworkState,
                     Plan, POLICY_CONTEXT, PORT_CONTEXT, Verification)


class C4Adapter(Protocol):
    environment: str
    evidence_source: str

    # Deadlines are absolute monotonic times. The adapter must enforce them in
    # its I/O and must never queue a write past the deadline.
    def read(self, deadline: float) -> NetworkState: ...
    def check(self, changes: tuple[Change, ...], revision: str, deadline: float) -> bool: ...
    def plan(self, changes: tuple[Change, ...], revision: str, deadline: float) -> Plan: ...
    # Live C4 must atomically admit maintenance/experiment state, revision and
    # single-use approval under its writer lock. The simulator has no remote lock.
    def apply(self, plan: Plan, operation_id: str, deadline: float) -> bool: ...
    # Return operation-bound, separately timestamped C4 evidence. TCP 8080
    # observations come from the monitoring reader.
    def verify(self, operation_id: str, after: float, deadline: float) -> Verification: ...


class SimulatedC4:
    environment = "simulated"
    evidence_source = "simulated-c4"

    def __init__(self, state, baseline, monitoring, monotonic):
        if state.environment != self.environment:
            raise ValueError("simulator requires simulated state")
        self.state = state
        self.baseline = baseline
        self.monitoring = monitoring
        self.monotonic = monotonic
        self.approved = None
        self.operations = set()

    def read(self, deadline):
        self.check_deadline(deadline)
        at = self.monitoring.wall()
        return replace(
            self.state,
            policy_evidence=Evidence(self.evidence_source, POLICY_CONTEXT, at),
            port_evidence=Evidence(self.evidence_source, PORT_CONTEXT, at),
            isolation_evidence=Evidence(self.evidence_source, ISOLATION_CONTEXT, at),
        )

    def check_deadline(self, deadline):
        if self.monotonic() >= deadline:
            raise TimeoutError

    def check(self, changes, revision, deadline):
        self.check_deadline(deadline)
        expected = replace(self.baseline, rules=tuple(rule for rule in self.baseline.rules if rule != FORWARD))
        return (revision == self.state.revision and changes == (Change("add", "a1", FORWARD),)
                and self.state.policy == expected)

    def plan(self, changes, revision, deadline):
        if not self.check(changes, revision, deadline):
            raise ValueError("simulated plan rejected")
        self.approved = Plan(revision, changes, f"simulated-{uuid4().hex}")
        return self.approved

    def apply(self, plan, operation_id, deadline):
        self.check_deadline(deadline)
        if plan != self.approved or operation_id in self.operations:
            return False
        self.approved = None
        if not self.check(plan.changes, plan.revision, deadline):
            return False
        rules = set(self.state.policy.rules) | {change.rule for change in plan.changes}
        policy = replace(self.state.policy, rules=tuple(rule for rule in self.baseline.rules if rule in rules))
        self.state = replace(self.state, policy=policy, revision=f"simulated-{len(self.operations) + 1}")
        self.operations.add(operation_id)
        self.monitoring.recovered()
        return True

    def verify(self, operation_id, after, deadline):
        self.check_deadline(deadline)
        if operation_id not in self.operations:
            raise ValueError("unknown simulated operation")
        self.monitoring.advance(0.1)
        return Verification(operation_id, self.read(deadline))


class OutcomeUnknown(Exception):
    """Submission might have reached C4. Reconcile using the same operation ID."""

    def __init__(self, operation_id):
        self.operation_id = operation_id
        super().__init__("protected recovery outcome unknown")


@dataclass(frozen=True)
class ProtectedRequest:
    operation: str
    operation_id: str
    lab_generation: str
    ticket: str
    intent_fingerprint: str
    observed_fingerprint: str
    budget_ms: str


class ProtectedC4:
    """One-shot client. This adapter is not installed in the recovery scheduler."""

    STATUSES = frozenset({"rejected", "admitted", "executing", "verified", "failed", "interrupted", "uncertain"})
    OPERATION = "restore_ipv4_forward_rule_10"

    def __init__(self, token, host="127.0.0.1", port=8767, monotonic=time.monotonic):
        from security.service import LISTENERS, TokenAuth

        TokenAuth(token)
        if host not in LISTENERS or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("protected recovery requires a loopback endpoint")
        self._token, self.host, self.port, self.monotonic = token, host, port, monotonic

    def _request(self, method, path, deadline, data=None):
        remaining = deadline - self.monotonic()
        if remaining <= 0:
            raise TimeoutError
        conn = http.client.HTTPConnection(self.host, self.port, timeout=min(20, remaining))
        try:
            headers = {"Authorization": "Bearer " + self._token}
            if data is not None:
                headers["Content-Type"] = "application/json"
            conn.request(method, path, json.dumps(data) if data is not None else None, headers=headers)
            response = conn.getresponse()
            raw = response.read(64 * 1024 + 1)
            if len(raw) > 64 * 1024 or self.monotonic() >= deadline:
                raise TimeoutError
            payload = json.loads(raw)
            if type(payload) is not dict:
                raise ValueError("invalid protected response")
            return response.status, payload
        finally:
            conn.close()

    def read(self, deadline):
        status, state = self._request("GET", "/recovery/state", deadline)
        if status != 200:
            raise ValueError("protected recovery read unavailable")
        return state

    def prepare(self, state, operation_id, deadline):
        if (not re.fullmatch(r"[0-9a-f]{32}", operation_id)
                or state.get("admission_enabled") is not True or state.get("scope") != "exact_missing_rule_10"):
            raise ValueError("protected recovery is not eligible")
        budget = min(20000, int((deadline - self.monotonic()) * 1000))
        if budget < 1:
            raise TimeoutError
        return ProtectedRequest(self.OPERATION, operation_id, state["lab_generation"], state["ticket"],
                                state["intent_fingerprint"], state["observed_fingerprint"], str(budget))

    def submit(self, request, deadline):
        if self.monotonic() >= deadline:
            raise TimeoutError
        try:
            status, record = self._request("POST", "/recovery/operations", deadline, asdict(request))
            if status in (400, 401, 403) or (status == 409 and record.get("error") == "correlation_conflict"):
                raise PermissionError("protected recovery request was rejected")
            return self._operation(status, record, request.operation_id)
        except PermissionError:
            raise
        except (OSError, ValueError, http.client.HTTPException):
            raise OutcomeUnknown(request.operation_id) from None

    def lookup(self, operation_id, deadline):
        if not re.fullmatch(r"[0-9a-f]{32}", operation_id):
            raise ValueError("invalid protected operation identifier")
        status, record = self._request("GET", "/recovery/operations/" + operation_id, deadline)
        if status == 404:
            return None
        return self._operation(status, record, operation_id)

    def _operation(self, status, record, operation_id):
        if (status not in (200, 409) or record.get("operation_id") != operation_id
                or record.get("principal") != "c5" or record.get("operation") != self.OPERATION
                or record.get("status") not in self.STATUSES):
            raise ValueError("protected operation status unavailable")
        return record

    def verification(self, record):
        from .models import RecoveryTrafficProof
        from .verifier import protected_traffic_verified

        if record.get("status") != "verified" or record.get("writes") != 1:
            return None
        try:
            proof = record["verification"]
            configuration = proof["configuration"]
            if not all(configuration[key] is True for key in ("in_sync", "exact_rule_10", "exact_rule_11")):
                return None
            traffic = RecoveryTrafficProof(**proof["traffic"])
            revision = {"lab_generation": record["lab_generation"],
                        "observed_fingerprint": configuration["observed_fingerprint"]}
            if protected_traffic_verified(traffic, revision, record["mutation_returned_monotonic_ns"],
                                          record["completed_monotonic_ns"]):
                return proof
        except (KeyError, TypeError, ValueError):
            pass
        return None
