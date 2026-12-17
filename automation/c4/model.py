"""Desired managed state for C4, derived only from the validated intent.

Every managed object is one *resource*: (device, kind, name) -> value.
Values are plain JSON so plans, fingerprints and evidence stay readable.
Nothing here touches a device.
"""
import hashlib
import json

from comparison.policy import compile_policy
from topology.model import TENANT_MTU, UNDERLAY_MTU, ospf_config

# ADR-004 apply order: fabric -> tunnels -> isolation policy -> tenant admission.
PHASES = {1: "fabric", 2: "tunnels", 3: "policy", 4: "admission"}
# Order of kinds inside a phase. Removals run in the reverse order.
RANK = {
    1: ["sysctl", "iface", "ospf"],
    2: ["ovs-bridge", "vxlan", "iface", "ovs-port"],
    3: ["veth", "ovs-bridge", "iface", "ovs-port", "flows"],
    4: ["admission"],
}
# Kinds whose unexpected extra objects C4 owns and therefore reports/removes.
OWNED_EXTRAS = ("ospf", "ovs-bridge", "ovs-port", "vxlan")
POLICY_BRIDGE = "br-policy"
TENANT_BRIDGE = "br-tenant"


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256(data):
    return hashlib.sha256(canonical(data).encode()).hexdigest()


def rid(device, kind, name):
    return f"{device}/{kind}/{name}"


def parse_stanzas(text):
    """FRR config text -> {stanza: sorted lines}. Only OSPF-relevant stanzas."""
    stanzas, current = {}, None
    for raw in text.splitlines():
        if not raw.strip() or raw.strip() in ("!", "exit", "end"):
            if raw.strip() in ("!", "exit", "end"):
                current = None
            continue
        if not raw.startswith(" "):
            line = raw.strip()
            current = line if line == "router ospf" or line.startswith("interface ") else None
            if current:
                stanzas.setdefault(current, [])
            continue
        if current:
            stanzas[current].append(raw.strip())
    # An interface stanza matters to C4 only when it carries OSPF settings.
    return {k: sorted(v) for k, v in stanzas.items()
            if k == "router ospf" or any("ospf" in line for line in v)}


class Desired:
    """Resources plus the compiled C3 entries needed to render flows."""

    def __init__(self, resources, entries, stage_leaf):
        self.resources = resources
        self.entries = entries
        self.stage_leaf = stage_leaf

    def ids(self):
        return list(self.resources)

    def summary(self):
        return {r: v["value"] for r, v in sorted(self.resources.items())}


def build(intent, plan, identities):
    resources = {}

    def put(phase, kind, device, name, value):
        resources[rid(device, kind, name)] = dict(
            phase=phase, kind=kind, device=device, name=name, value=value)

    # Phase 1: fabric addressing, forwarding and OSPF.
    ports = {n: [] for n in plan["devices"]}
    for link in plan["links"]:
        for role in ("leaf", "spine"):
            node, port = link[role], link[role + "_port"]
            ports[node].append(port)
            put(1, "iface", node, port, {"mtu": UNDERLAY_MTU, "up": True,
                                         "ipv4": [link[role + "_ip"]]})
    for node, device in plan["devices"].items():
        put(1, "sysctl", node, "net.ipv4.ip_forward", "1")
        for scope in ["all", "default"] + sorted(ports[node]):
            put(1, "sysctl", node, f"net.ipv4.conf.{scope}.rp_filter", "0")
        if "loopback" in device:
            put(1, "iface", node, "lo", {"up": True, "ipv4": [device["loopback"] + "/32"]})
        for stanza, lines in parse_stanzas(ospf_config(plan, node)).items():
            put(1, "ospf", node, stanza, lines)

    # Phase 2: tenant switching bridge, VXLAN tunnels and access ports.
    for leaf in plan["leaves"]:
        put(2, "ovs-bridge", leaf, TENANT_BRIDGE, {"datapath_type": "netdev",
            "fail_mode": "standalone", "protocols": "OpenFlow13"})
        put(2, "iface", leaf, TENANT_BRIDGE, {"up": True, "ipv6_off": True})
    for t in plan["tunnels"]:
        put(2, "vxlan", t["local"], t["port"], {"vni": t["vni"], "local": t["local_ip"],
            "remote": t["remote_ip"], "dstport": 4789, "learning": False})
        put(2, "iface", t["local"], t["port"], {"mtu": TENANT_MTU, "up": True, "ipv6_off": True})
        put(2, "ovs-port", t["local"], t["port"], {"bridge": TENANT_BRIDGE, "tag": t["vlan"],
                                                   "vlan_mode": "access", "attached": True})
    stage = plan.get("stage")
    stage_leaf = None
    for a in plan["attachments"]:
        leaf, port = a["leaf"], a["port"]
        put(2, "iface", leaf, port, {"mtu": TENANT_MTU, "ipv6_off": True})
        put(4, "admission", leaf, port, {"up": True})
        if a["id"] == stage:
            stage_leaf = leaf
            # Phase 3: A1's policy stage, eth3 -> br-policy -> policy-out == fabric-in -> br-tenant.
            put(3, "veth", leaf, "policy-out", {"peer": "fabric-in"})
            for p in ("policy-out", "fabric-in"):
                put(3, "iface", leaf, p, {"mtu": TENANT_MTU, "up": True, "ipv6_off": True})
            put(3, "ovs-bridge", leaf, POLICY_BRIDGE, {"datapath_type": "netdev",
                "fail_mode": "secure", "protocols": "OpenFlow13"})
            put(3, "iface", leaf, POLICY_BRIDGE, {"up": True, "ipv6_off": True})
            for p in (port, "policy-out"):
                put(3, "ovs-port", leaf, p, {"bridge": POLICY_BRIDGE, "tag": None,
                                             "vlan_mode": None, "attached": True})
            put(3, "ovs-port", leaf, "fabric-in", {"bridge": TENANT_BRIDGE, "tag": a["vlan"],
                                                   "vlan_mode": "access", "attached": True})
            put(3, "flows", leaf, POLICY_BRIDGE, {"missing": [], "extra": []})
        else:
            put(2, "ovs-port", leaf, port, {"bridge": TENANT_BRIDGE, "tag": a["vlan"],
                                            "vlan_mode": "access", "attached": True})
    entries = compile_policy(intent, identities) if stage_leaf else []
    return Desired(resources, entries, stage_leaf)


def physical_layout(plan):
    """What C4 cannot change: nodes, cables and tenant endpoints."""
    return dict(
        devices=sorted(plan["devices"]),
        links=sorted((l["leaf"], l["leaf_port"], l["spine"], l["spine_port"]) for l in plan["links"]),
        attachments=sorted((a["id"], a["leaf"], a["port"], a["ipv4_cidr"], a["ipv6_cidr"])
                           for a in plan["attachments"]),
        stage=plan.get("stage"))


def project(actual, desired):
    """Compare only the keys C4 declares; extra observed detail is kept for evidence."""
    if isinstance(desired, dict) and isinstance(actual, dict):
        return {k: actual.get(k) for k in desired}
    return actual


def sort_key(change):
    phase, kind = change["phase"], change["kind"]
    return phase, RANK[phase].index(kind), change["device"], change["name"]


def delta(desired, observed):
    """Ordered changes: removals first (reverse order), then adds/modifies in ADR order."""
    adds, removes = [], []
    for r, spec in desired.resources.items():
        before = observed.get(r)
        if before is None:
            action = "add"
        elif project(before, spec["value"]) != spec["value"]:
            action = "modify"
        else:
            continue
        adds.append(dict(id=r, action=action, phase=spec["phase"], kind=spec["kind"],
                         device=spec["device"], name=spec["name"], before=before,
                         after=spec["value"]))
    for r, before in observed.items():
        if r in desired.resources or before is None:
            continue
        device, kind, name = r.split("/", 2)
        phase = 3 if (kind == "ovs-bridge" and name == POLICY_BRIDGE) else (1 if kind == "ospf" else 2)
        removes.append(dict(id=r, action="remove", phase=phase, kind=kind, device=device,
                            name=name, before=before, after=None))
    adds.sort(key=sort_key)
    removes.sort(key=sort_key, reverse=True)
    # A recreated VXLAN device loses its interface settings: re-apply them too.
    recreated = {(c["device"], c["name"]) for c in adds if c["kind"] == "vxlan" and c["action"] == "modify"}
    for device, name in recreated:
        r = rid(device, "iface", name)
        if r not in {c["id"] for c in adds} and r in desired.resources:
            spec = desired.resources[r]
            adds.append(dict(id=r, action="modify", phase=2, kind="iface", device=device,
                             name=name, before=observed.get(r), after=spec["value"],
                             reason="re-apply after VXLAN recreation"))
        adds.sort(key=sort_key)
    return removes + adds
