"""Confirm monitoring health and compare read-back policy against intent."""

import math
from dataclasses import replace

from .models import (Change, Decision, Evidence, FORWARD, ISOLATION_CONTEXT, MonitoringState,
                     NetworkState, Policy, POLICY_CONTEXT, PORT_CONTEXT, REPLY)


def fresh(at, now, max_age, after=-math.inf):
    return type(at) in (int, float) and 0 < at <= now and after < at and now - at < max_age


def monitoring_issue(data, mode, now, max_age, identity):
    if type(data) is not MonitoringState or data.environment != mode or data.scrape_up is not True:
        return "monitoring_unavailable"
    if data.identity != identity:
        return "monitoring_identity_mismatch"
    if data.icmp_stale is not False or data.tcp_stale is not False:
        return "monitoring_stale"
    for timestamp in (data.icmp_at, data.tcp_at, data.scrape_at):
        if not fresh(timestamp, now, max_age):
            return "monitoring_stale"
    if not math.isfinite(now) or data.icmp_at > data.scrape_at or data.tcp_at > data.scrape_at:
        return "monitoring_stale"
    if type(data.link_up) is not int or data.link_up != 1:
        return "network_unhealthy"
    if type(data.tcp_up) is not int or data.tcp_up not in (0, 1):
        return "service_unknown"
    return None


def state_issue(state, mode, source, now, max_age, after=-math.inf):
    if (type(state) is not NetworkState or state.environment != mode
            or type(state.revision) is not str or not state.revision
            or type(state.policy) is not Policy):
        return "c4_state_invalid"
    if state.healthy is not True:
        return "c4_unhealthy"
    if state.backend != "openflow":
        return "backend_unsupported"
    if state.other_policy_clean is not True:
        return "unexpected_policy"
    for field, context in (
        ("policy", POLICY_CONTEXT), ("port", PORT_CONTEXT), ("isolation", ISOLATION_CONTEXT),
    ):
        evidence = getattr(state, f"{field}_evidence")
        if (type(evidence) is not Evidence or evidence.source != source or evidence.context != context
                or not fresh(evidence.at, now, max_age, after)):
            return f"{field}_evidence_invalid"
    if state.port_8081_blocked is not True:
        return "port_8081_unverified"
    if state.tenants_isolated is not True:
        return "tenant_isolation_unverified"
    return None


class Detector:
    def __init__(self, baseline, mode, max_age):
        if (baseline.stage != "a1" or baseline.default_action != "drop"
                or baseline.rules.count(FORWARD) != 1 or baseline.rules.count(REPLY) != 1):
            raise ValueError("baseline must contain the approved forward and reply rules")
        self.baseline = baseline
        self.mode = mode
        self.max_age = max_age
        self.expected_missing = replace(baseline, rules=tuple(rule for rule in baseline.rules if rule != FORWARD))

    def inspect(self, data, state, now, identity, evidence_source):
        issue = state_issue(state, self.mode, evidence_source, now, self.max_age)
        if issue not in {"c4_state_invalid", "c4_unhealthy", "backend_unsupported", "policy_evidence_invalid"}:
            if state.policy not in (self.baseline, self.expected_missing):
                return Decision("unexpected_policy")
        issue = issue or monitoring_issue(data, self.mode, now, self.max_age, identity)
        if issue:
            return Decision(issue)
        if state.policy == self.baseline:
            return Decision("service_up" if data.tcp_up == 1 else "policy_intact")
        if data.tcp_up != 0:
            return Decision("service_up")
        return Decision("eligible_policy", (Change("add", "a1", FORWARD),), state.revision)
