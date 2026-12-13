"""Verify the full policy and independent post-change network observations."""

from .detector import fresh, monitoring_issue, state_issue
from .models import Verification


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
