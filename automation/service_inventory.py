"""Check that every monitoring probe measures the service the validated intent says it does.

ADR-007 (C7) found the dashboard green because it measured the wrong tenant's path.
The probe definitions live in the monitoring code; this check ties them back to the
C1 intent so a probe can never silently point at the wrong tenant, host or address.
Tenants share addresses (ADR-002), so a probe is identified by tenant + source +
destination + address together, never by IP alone.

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


def check(intent, probes):
    """Problems found (empty list = every probe matches the intent)."""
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
    return problems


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
    count = len(monitored_probes())
    print(f"{'PASS' if ok else 'FAIL'} service inventory: {count} probes checked against {path.name}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
