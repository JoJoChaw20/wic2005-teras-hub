"""Fixed, read-only endpoint controls for guarded recovery in the built-in lab."""

from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys

from monitoring.live_probe import ADDRESSES, Probe, request_identity


def identified(family, port, identity):
    result = request_identity(Probe(family, port), identity)
    return result.outcome == "success" and result.identity == identity


def denied(family, port):
    result = request_identity(Probe(family, port))
    return result.outcome == "timeout" and result.connected is False


def icmp6():
    return subprocess.run(["ping", "-6", "-n", "-c", "1", "-W", "1", ADDRESSES[6]],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5).returncode == 0


def no_route(family, address):
    result = subprocess.run(["ip", f"-{family}", "route", "get", address], capture_output=True,
                            text=True, timeout=1)
    return result.returncode != 0 and "Network is unreachable" in result.stderr


def controls(node, stage):
    if node == "a1":
        tests = [(f"a1_ipv4_{'denied' if stage == 'before' else 'a2'}",
                  denied if stage == "before" else identified,
                  (4, 8080) if stage == "before" else (4, 8080, "a2")),
                 ("a1_ipv6_a2", identified, (6, 8080, "a2")), ("a1_ipv6_icmp", icmp6, ())]
        tests += [(f"a1_ipv{family}_8081_denied", denied, (family, 8081)) for family in (4, 6)]
    elif node == "a2":
        tests = [(f"a2_local_ipv{family}_{port}", identified, (family, port, "a2"))
                 for family in (4, 6) for port in (8080, 8081)]
    elif node == "b1":
        tests = [(f"b1_ipv{family}_b2", identified, (family, 8080, "b2")) for family in (4, 6)]
    elif node == "sensor":
        tests = [(f"bms_to_tenants_ipv{family}_unroutable", no_route, (family, ADDRESSES[family]))
                 for family in (4, 6)]
    else:
        raise ValueError("unknown control node")
    if node in ("a1", "b1"):
        tests += [(f"{node}_to_bms_ipv{family}_unroutable", no_route, (family, address))
                  for family, address in ((4, "10.3.2.20"), (6, "fd00:4903:2::20"))]
    with ThreadPoolExecutor(max_workers=len(tests)) as pool:
        pending = {name: pool.submit(probe, *args) for name, probe, args in tests}
        return {name: result.result() for name, result in pending.items()}


if __name__ == "__main__":
    print(json.dumps(controls(*sys.argv[1:])))
