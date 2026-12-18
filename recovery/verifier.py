"""Verify the full policy and independent post-change network observations."""

from .detector import fresh, monitoring_issue, state_issue
from .models import RecoveryTrafficProof, Verification


def protected_traffic_verified(proof, revision, after, latest):
    return (type(proof) is RecoveryTrafficProof
            and proof.lab_generation == revision["lab_generation"]
            and proof.observed_fingerprint == revision["observed_fingerprint"]
            and type(proof.started_monotonic_ns) is int and type(proof.completed_monotonic_ns) is int
            and after < proof.started_monotonic_ns <= proof.completed_monotonic_ns <= latest
            and latest - proof.completed_monotonic_ns < 15_000_000_000
            and all(flag is True for flag in (proof.ipv4_8080_a2,
                    proof.ipv4_8081_pre_handshake_timeout, proof.ipv4_8081_a2_positive_control,
                    proof.ipv6_connectivity, proof.ipv6_8080_a2, proof.tenant_isolation)))


def verify(result, data, baseline, operation_id, identity, evidence_source, after, now, max_age):
    if type(result) is not Verification or result.operation_id != operation_id:
        return "verification_invalid"
    issue = state_issue(result.state, identity.environment, evidence_source, now, max_age, after)
    issue = issue or monitoring_issue(data, identity.environment, now, max_age, identity)
    if issue:
        return issue
    if result.state.policy != baseline:
        return "post_change_policy_differs"
    if (data.tcp_up != 1 or not fresh(data.tcp_at, now, max_age, after)
            or not fresh(data.icmp_at, now, max_age, after)):
        return "post_change_tcp_unverified"
    return None
