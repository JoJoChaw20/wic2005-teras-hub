"""Recovery data exchanged with monitoring and the C4 adapter."""

import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Rule:
    id: int
    match: str

    @classmethod
    def from_mapping(cls, fields):
        fields = dict(fields)
        rule_id = fields.pop("id")
        if type(rule_id) is not int:
            raise ValueError("rule ID must be an integer")
        fields.pop("description", None)
        return cls(rule_id, json.dumps(fields, sort_keys=True, separators=(",", ":")))


FORWARD = Rule.from_mapping(dict(id=10, action="allow", family="ipv4", protocol="tcp",
                                 src="a1", dst="a2", dst_port=8080))
REPLY = Rule.from_mapping(dict(id=11, action="allow", family="ipv4", protocol="tcp",
                               src="a2", dst="a1", src_port=8080))


@dataclass(frozen=True)
class Policy:
    rules: tuple[Rule, ...]
    stage: str = "a1"
    default_action: str = "drop"

    @classmethod
    def from_intent(cls, path: Path):
        policy = yaml.safe_load(path.read_text(encoding="utf-8"))["policy"]
        rules = tuple(map(Rule.from_mapping, policy["rules"]))
        if (policy["stage"] != "a1" or policy["default_action"] != "drop"
                or len({rule.id for rule in rules}) != len(rules)
                or FORWARD not in rules or REPLY not in rules):
            raise ValueError("intent does not match the approved A1 IPv4 rule and reply")
        return cls(rules)


@dataclass(frozen=True)
class Evidence:
    source: str
    context: str
    at: float


POLICY_CONTEXT = "a1/openflow-policy"
PORT_CONTEXT = "a1/a2/tcp/8081"
ISOLATION_CONTEXT = "teras-hub/tenant-isolation"
RECOVERY_SCOPE = "a1/startup/a2/tcp/8080"


@dataclass(frozen=True)
class NetworkState:
    environment: str
    revision: str
    backend: str
    healthy: bool
    other_policy_clean: bool
    port_8081_blocked: bool
    tenants_isolated: bool
    policy: Policy
    policy_evidence: Evidence | None = None
    port_evidence: Evidence | None = None
    isolation_evidence: Evidence | None = None


@dataclass(frozen=True)
class ProbeIdentity:
    environment: str
    source: str
    tenant: str
    target: str
    address: str
    port: int = 8080


@dataclass(frozen=True)
class TcpObservation:
    sequence: int
    at: float
    status: int


@dataclass(frozen=True)
class MonitoringState:
    environment: str
    scrape_up: bool
    scrape_at: float
    link_up: int
    icmp_stale: bool
    icmp_at: float
    tcp_up: int
    tcp_stale: bool
    tcp_at: float
    identity: ProbeIdentity | None = None
    tcp_history: tuple[TcpObservation, ...] | None = None


@dataclass(frozen=True)
class Change:
    operation: str
    stage: str
    rule: Rule


@dataclass(frozen=True)
class Plan:
    revision: str
    changes: tuple[Change, ...]
    approval_id: str


@dataclass(frozen=True)
class Verification:
    operation_id: str
    state: NetworkState


@dataclass(frozen=True)
class RecoveryTrafficProof:
    """Independent, revision-bound observations for a protected operation."""

    lab_generation: str
    observed_fingerprint: str
    started_monotonic_ns: int
    completed_monotonic_ns: int
    ipv4_8080_a2: bool
    ipv4_8081_pre_handshake_timeout: bool
    ipv4_8081_a2_positive_control: bool
    ipv6_connectivity: bool
    ipv6_8080_a2: bool
    tenant_isolation: bool


@dataclass(frozen=True)
class Modes:
    maintenance: bool = False
    experiment: bool = False


@dataclass(frozen=True)
class Decision:
    reason: str
    changes: tuple[Change, ...] = ()
    revision: str = ""


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    operation_id: str
