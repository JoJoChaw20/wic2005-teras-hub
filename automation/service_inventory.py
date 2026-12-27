"""Check that every monitoring probe measures the service the validated intent says it does.

ADR-007 (C7) found the dashboard green because it measured the wrong tenant's path.
The probe definitions live in the monitoring code; this check ties them back to the
C1 intent so a probe can never silently point at the wrong tenant, host or address.
Tenants share addresses (ADR-002), so a probe is identified by tenant + source +
destination + address together, never by IP alone. It also requires every tenant to
be probed or listed in UNMONITORED with a reason, so no tenant is silently unmeasured.

Run: python3 automation/service_inventory.py [intent.yaml]
"""
import inspect
import ipaddress
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# The research stream accepts only body "b2" as success (monitoring/research_history.py).
RESEARCH_IDENTITY = "b2"

# Coverage rule (ADR-007 lesson: an unmeasured service looks healthy). Every tenant
# in the intent needs a live service probe, or an entry here with the reason it has none.
UNMONITORED = {
    "bms": "no defined BMS service to probe yet; BMS isolation is tested by the C3 packet "
           "matrix and C5 recovery controls; live BMS monitoring is accepted future work",
}


def monitored_probes():
    """Every probe the C5/C7 workers run, with the HTTP identity each one expects."""
    from monitoring.live_probe import PROBES, request_identity
    from monitoring.research_history import RESEARCH_PROBES
    startup_identity = inspect.signature(request_identity).parameters["identity"].default
    probes = []
    for probe in PROBES:
        labels = probe.labels()
        probes.append(dict(labels, identity=None if labels["port"] is None else startup_identity))
    for labels in RESEARCH_PROBES:
        probes.append(dict(labels, identity=RESEARCH_IDENTITY))
    return probes


def coverage(intent, probes, exceptions=None):
    """Problems if a tenant is neither probed nor a recorded exception, or an exception is stale."""
    exceptions = UNMONITORED if exceptions is None else exceptions
    tenants = [t["id"] for t in intent["tenants"]]
    probed = {p["tenant"] for p in probes if p.get("port") is not None}
    problems = []
    for tenant in tenants:
        if tenant not in probed and tenant not in exceptions:
            problems.append(f"tenant {tenant!r} has no live service probe and no recorded exception")
    for tenant in exceptions:
        if tenant not in tenants:
            problems.append(f"exception for {tenant!r}, which is not a tenant in the intent")
        elif tenant in probed:
            problems.append(f"exception for {tenant!r}, which is now probed: remove the exception")
    return problems


def check(intent, probes, exceptions=None):
    """Problems found (empty list = every probe matches the intent and every tenant is covered)."""
    hosts = {a["id"]: a for a in intent["attachments"]}
    tenants = {t["id"] for t in intent["tenants"]}
    problems = []
    for p in probes:
        name = p.get("probe", "?")
        src, dst = hosts.get(p["source"]), hosts.get(p["destination"])
        if p["tenant"] not in tenants:
            problems.append(f"{name}: tenant {p['tenant']!r} is not in the intent")
        if src is None or dst is None:
            problems.append(f"{name}: source or destination is not an attachment in the intent")
            continue
        if p["source"] == p["destination"]:
            problems.append(f"{name}: source and destination are the same host")
        for role, host in (("source", src), ("destination", dst)):
            if host["tenant"] != p["tenant"]:
                problems.append(f"{name}: {role} {host['id']} is in tenant {host['tenant']!r}, "
                                f"probe says {p['tenant']!r}")
        key = {4: "ipv4", 6: "ipv6"}.get(p["family"])
        if key is None:
            problems.append(f"{name}: unknown address family {p['family']!r}")
            continue
        if ipaddress.ip_address(p["address"]) != ipaddress.ip_address(str(dst[key])):
            problems.append(f"{name}: probes {p['address']} but {dst['id']} is {dst[key]} in the intent")
        same = [h["id"] for h in hosts.values() if h["tenant"] == p["tenant"] and h["id"] != dst["id"]
                and ipaddress.ip_address(str(h[key])) == ipaddress.ip_address(p["address"])]
        if same:
            problems.append(f"{name}: address {p['address']} is ambiguous in tenant {p['tenant']!r} "
                            f"({', '.join(same)} also uses it)")
        if p["identity"] is not None and p["identity"] != dst["id"]:
            problems.append(f"{name}: expects HTTP identity {p['identity']!r} from {dst['id']}")
    return problems + coverage(intent, probes, exceptions)


def check_file(path):
    """C1-validate the intent, then check every probe against it. Returns (ok, lines)."""
    from automation.validate import validate
    ok, message, _ = validate(path)
    if not ok:
        return False, [f"intent is invalid: {message}"]
    problems = check(yaml.safe_load(Path(path).read_text(encoding="utf-8")), monitored_probes())
    return not problems, problems


def main(argv):
    path = Path(argv[1]) if len(argv) > 1 else ROOT / "intent/teras-hub.yaml"
    ok, problems = check_file(path)
    for line in problems:
        print("MISMATCH", line)
    for tenant, reason in sorted(UNMONITORED.items()):
        print(f"NOT MONITORED {tenant}: {reason}")
    count = len(monitored_probes())
    print(f"{'PASS' if ok else 'FAIL'} service inventory: {count} probes checked against {path.name}; "
          f"every tenant probed or a recorded exception")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
