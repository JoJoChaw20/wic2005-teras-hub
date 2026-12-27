#!/usr/bin/env python3
"""C1 / pipeline stage 1: check an intent file before anything touches the network (ADR-001).

    python3 automation/validate.py intent/teras-hub.yaml                     # exit 0 valid, 1 invalid
    python3 automation/validate.py intent/teras-hub.yaml --emit-json x.json  # also save the JSON checked

Three checks, in order; the first failure stops:
  1. read the YAML;
  2. YANG instance validation: yanglint checks the data against yang/teras-hub.yang
     (structure, types, references, uniqueness, tenant and policy rules);
  3. semantic preflight: address arithmetic YANG can't do well (Python ipaddress):
     block membership, host bits, overlaps, hosts inside their tenant's subnet.

The YAML is only translated, never corrected: wrong values reach yanglint as they are.
On success it prints the intent fingerprint, which C4 records (ADR-004): the SHA-256 of the
checked data in canonical JSON (keys sorted, no spaces). Comments, spacing and key order in the
YAML do not change it; list order does, because the order of policy rules matters.
"""
import argparse
import hashlib
import ipaddress
import json
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODULE = ROOT / "yang" / "teras-hub.yang"
SEARCH = [pathlib.Path(p) for p in ("/usr/local/share/yang/modules/ietf", "/usr/share/yang/modules/ietf")]
BLOCK4 = ipaddress.ip_network("10.3.0.0/16")
BLOCK6 = ipaddress.ip_network("fd00:4903::/32")

# YAML list names (plural) -> YANG list names (singular). Other keys: '_' -> '-'.
LISTS = {"devices": "device", "links": "link", "tenants": "tenant",
         "attachments": "attachment", "rules": "rule"}


def node_name(key):
    return LISTS.get(key, str(key).replace("_", "-"))


def translate(value):
    """Rename keys recursively; copy every value unchanged."""
    if isinstance(value, dict):
        return {node_name(k): translate(v) for k, v in value.items()}
    if isinstance(value, list):
        return [translate(v) for v in value]
    return value


def to_json(intent):
    return {"teras-hub:network": translate(intent)}


def yang_check(data, *, timeout=None):
    """(ok, messages) from yanglint -t config."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(data)
    cmd = ["yanglint", "-t", "config"]
    for p in SEARCH:
        if p.is_dir():
            cmd += ["-p", str(p)]
    try:
        p = subprocess.run(cmd + [str(MODULE), f.name], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        # A slow check is a failed check: report it, never an unhandled exception.
        return False, f"yanglint did not finish within {timeout} s"
    finally:
        pathlib.Path(f.name).unlink()
    lines = [line for line in (p.stdout + p.stderr).splitlines() if not line.startswith("YANGLINT[E]")]
    return p.returncode == 0, "\n".join(lines).strip()


def net(value, what, problems):
    """A strict network (no host bits), or None with a problem recorded."""
    try:
        return ipaddress.ip_network(str(value), strict=True)
    except ValueError:
        problems.append(f"{what}: {value} has host bits set (use the network address)")
        return None


def preflight(intent):
    """Address arithmetic. Runs only on intent that already passed the YANG model."""
    problems = []
    res = intent["reserved"]
    underlay = net(res["underlay"], "reserved underlay", problems)
    mgmt = net(res["management"], "reserved management", problems)
    if underlay and mgmt and underlay.overlaps(mgmt):
        problems.append(f"reserved ranges overlap: {underlay} and {mgmt}")

    # Underlay: every link /30 and loopback inside the underlay pool, nothing overlapping.
    links = []
    for link in intent["links"]:
        n = net(link["subnet"], f"link {link['id']}", problems)
        if n is None:
            continue
        if underlay and not n.subnet_of(underlay):
            problems.append(f"link {link['id']}: {n} is outside the underlay pool {underlay}")
        for other_id, other in links:
            if n.overlaps(other):
                problems.append(f"link {link['id']}: {n} overlaps link {other_id} ({other})")
        links.append((link["id"], n))
    for dev in intent["devices"]:
        if "loopback" not in dev:
            continue
        lo = ipaddress.ip_address(dev["loopback"])
        if underlay and lo not in underlay:
            problems.append(f"device {dev['name']}: loopback {lo} is outside the underlay pool {underlay}")
        for link_id, n in links:
            if lo in n:
                problems.append(f"device {dev['name']}: loopback {lo} is inside link {link_id} ({n})")

    # Tenants: strict prefixes, inside the group block, clear of reserved ranges, and only the
    # deliberate start-up/research pair may overlap (and only exactly, never the protected BMS).
    tenants = {}
    for t in intent["tenants"]:
        v4 = net(t["ipv4_subnet"], f"tenant {t['id']}", problems)
        v6 = net(t["ipv6_prefix"], f"tenant {t['id']}", problems)
        if v4 is None or v6 is None:
            continue
        for r in (underlay, mgmt):
            if r and v4.overlaps(r):
                problems.append(f"tenant {t['id']}: {v4} overlaps the reserved range {r}")
        for other_id, (o4, o6, oprot) in tenants.items():
            prot = t.get("protected", False) or oprot
            if v4.overlaps(o4) and (prot or v4 != o4):
                problems.append(f"tenant {t['id']}: {v4} overlaps tenant {other_id} ({o4})")
            if v6.overlaps(o6) and (prot or v6 != o6):
                problems.append(f"tenant {t['id']}: {v6} overlaps tenant {other_id} ({o6})")
        tenants[t["id"]] = (v4, v6, t.get("protected", False))

    # Endpoints: inside their tenant's subnet and prefix, not the network or broadcast address.
    for a in intent["attachments"]:
        if a["tenant"] not in tenants:
            continue
        v4, v6, _ = tenants[a["tenant"]]
        ip4, ip6 = ipaddress.ip_address(a["ipv4"]), ipaddress.ip_address(a["ipv6"])
        if ip4 not in v4:
            problems.append(f"attachment {a['id']}: {ip4} is outside its tenant subnet {v4}")
        elif ip4 in (v4.network_address, v4.broadcast_address):
            problems.append(f"attachment {a['id']}: {ip4} is the network or broadcast address of {v4}")
        if ip6 not in v6:
            problems.append(f"attachment {a['id']}: {ip6} is outside its tenant prefix {v6}")
    return problems


def fingerprint(intent):
    """SHA-256 of the intent's data in canonical JSON: keys sorted, list order kept."""
    canon = json.dumps(to_json(intent), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def validate(path, emit=None, *, timeout=None):
    """(ok, message, sha256-of-intent-or-None)."""
    try:
        raw = pathlib.Path(path).read_bytes()
        intent = yaml.safe_load(raw) or {}
    except (OSError, yaml.YAMLError) as e:
        return False, f"can't read {path}: {e}", None
    if not isinstance(intent, dict):
        return False, f"{path} isn't a YAML mapping", None
    data = json.dumps(to_json(intent), indent=2)
    if emit:
        pathlib.Path(emit).write_text(data + "\n")
    ok, msg = yang_check(data, timeout=timeout)
    if not ok:
        return False, msg, None
    problems = preflight(intent)
    if problems:
        return False, "\n".join(f"preflight: {p}" for p in problems), None
    return True, "", fingerprint(intent)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("intent")
    ap.add_argument("--emit-json", metavar="FILE")
    a = ap.parse_args()
    ok, msg, digest = validate(a.intent, a.emit_json)
    if ok:
        print(f"VALID: {a.intent} matches {MODULE.name} and passes the preflight")
        print(f"intent fingerprint (sha256, canonical JSON): {digest}")
        return 0
    print(f"INVALID: {a.intent}")
    print(msg)
    return 1


if __name__ == "__main__":
    sys.exit(main())
