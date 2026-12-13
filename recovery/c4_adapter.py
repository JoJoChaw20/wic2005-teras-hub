"""Conceptual C4 contract and an explicitly simulated implementation."""

from dataclasses import replace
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
