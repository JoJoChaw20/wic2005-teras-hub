"""Live C2 assertions. Every invocation writes a separate evidence directory."""

import json
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager

from topology.routing import expected_fabric, read_fabric


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def ping(lab, src, dst, version=4, size=None, count=2):
    args = ["ping", f"-{version}", "-c", str(count), "-W", "1", "-i", "0.2"]
    if size is not None:
        args += ["-M", "do", "-s", str(size)]
    proc = lab.nodes[src].popen(
        args + [dst], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    out, _ = proc.communicate(timeout=15)
    return proc.returncode == 0, out


@contextmanager
def capture(lab, nodes, directory, interface, expression):
    """Start all receivers before sending. A failed capture cannot prove isolation."""
    directory.mkdir(parents=True, exist_ok=True)
    processes = {}
    paths = {node: directory / f"{node}.pcap" for node in nodes}
    # Capture to the Linux filesystem first. Per-packet writes to a Desktop
    # bind mount can stall tcpdump long enough to overflow its receive ring.
    local = {node: lab.temp / f"{node}.pcap" for node in nodes}
    try:
        for node, path in local.items():
            args = [
                "tcpdump",
                "-Z",
                "root",
                "--immediate-mode",
                "-s",
                "2048",
                "-B",
                "8192",
                "-n",
                "-i",
                interface,
                "-w",
                str(path),
                expression,
            ]
            proc = lab.nodes[node].popen(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
            )
            processes[node] = proc
            if not select.select([proc.stderr], [], [], 5)[0]:
                raise RuntimeError(f"{node}: tcpdump start timed out")
            line = proc.stderr.readline()
            if "data link type" in line:
                line = proc.stderr.readline()
            if "listening on" not in line:
                raise RuntimeError(f"{node}: tcpdump failed: {line}")
        yield paths
        time.sleep(0.5)
    finally:
        for proc in processes.values():
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
        stats = {}
        for node, proc in processes.items():
            _, stderr = proc.communicate(timeout=5)
            stats[node] = {"exit": proc.returncode, "stats": stderr}
            if local[node].exists():
                shutil.copyfile(local[node], paths[node])
                local[node].unlink()
        save(directory / "capture.json", stats)
    for node, result in stats.items():
        if result["exit"] or not re.search(
            r"^0 packets dropped by kernel", result["stats"], re.MULTILINE
        ):
            raise RuntimeError(f"{node}: unreliable capture {result}")


def smoke(lab, evidence):
    print(
        "SMOKE: unique namespaces, FULL peers, two OSPF paths per remote VTEP, "
        "six successful directions and observed spine ICMP."
    )
    ns = {n: lab.cmd(n, "readlink", "/proc/self/ns/net").strip() for n in lab.nodes}
    if len(set(ns.values())) != len(ns):
        raise RuntimeError(f"Shared namespace: {ns}")
    fabric = lab.wait_routes()
    save(evidence / "smoke.json", {"namespaces": ns, **fabric})
    with capture(lab, lab.plan["spines"], evidence / "underlay", "any", "icmp") as paths:
        for leaf in lab.plan["leaves"]:
            for peer in lab.plan["leaves"]:
                if leaf != peer:
                    ip = lab.plan["devices"][peer]["loopback"]
                    ok, out = ping(lab, leaf, ip)
                    print(f"{leaf} -> {peer}\n{out}", end="")
                    if not ok:
                        raise RuntimeError(f"{leaf} cannot reach {peer} loopback")
    probes = {n: lab.cmd(n, "tcpdump", "-nn", "-r", p) for n, p in paths.items()}
    save(evidence / "underlay" / "icmp.json", probes)
    if not any("echo request" in text for text in probes.values()):
        raise RuntimeError("No underlay probe observed at a spine")
    print("PASS smoke")


SEND = """
import json,sys
from scapy.all import Ether, IP, IPv6, UDP, Raw, sendp, get_if_hwaddr
src, hosts, token = sys.argv[1:]
hosts = json.loads(hosts)
packets = []
for dst, host in hosts.items():
    if dst == src:
        continue
    for family, layer in (("ipv4", IP), ("ipv6", IPv6)):
        mark = f"{token}/{src}/{dst}/{family}"
        packets.append(Ether(src=get_if_hwaddr('eth0'),dst=host['mac']) /
                       layer(src=hosts[src][family],dst=host[family]) /
                       UDP(sport=39001,dport=39002) / Raw(mark.encode()))
sendp(packets,iface='eth0',count=2,inter=.01,verbose=False)
"""


def isolation(lab, directory, hosts, check):
    """Test every ordered endpoint pair with real, direct-MAC frames in both families."""
    from scapy.all import UDP, PcapReader

    print(
        "ISOLATION: each marker must leave its sender. Same-tenant receivers "
        "must see it and other tenants including BMS must see zero."
    )
    targets = {
        n: {
            "ipv4": a["ipv4"],
            "ipv6": a["ipv6"],
            "mac": json.loads(lab.cmd(n, "ip", "-j", "link", "show", "eth0"))[0]["address"],
        }
        for n, a in hosts.items()
    }
    token = f"TERAS-{time.monotonic_ns()}"
    with capture(lab, hosts, directory / "isolation", "eth0", "udp dst port 39002") as paths:
        for src in hosts:
            lab.cmd(src, sys.executable, "-c", SEND, src, json.dumps(targets), token)
    observed = {}
    for node, path in paths.items():
        with PcapReader(str(path)) as reader:
            observed[node] = [bytes(p[UDP].payload) for p in reader if UDP in p]
    for src, a in hosts.items():
        for dst, b in hosts.items():
            if src == dst:
                continue
            for family in ("ipv4", "ipv6"):
                marker = f"{token}/{src}/{dst}/{family}".encode()
                sent = observed[src].count(marker)
                received = observed[dst].count(marker)
                same = a["tenant"] == b["tenant"]
                label = "positive" if same else "isolation"
                check(
                    f"{label}-{src}-{dst}-{family}",
                    sent == 2 and (received > 0 if same else received == 0),
                    {"sent": sent, "received": received},
                )


def vxlan_capture(lab, directory, hosts, check, failed_spine=None):
    """Count observed packets by VNI. With one spine down, all VNIs must use the survivor."""
    print(
        "VXLAN: all three VNIs must be present on the fabric. An offline spine "
        "must carry none. 1450-byte IPv4 and IPv6 probes must fit a 1500-byte outer IP packet."
    )
    with capture(lab, lab.plan["spines"], directory / "vxlan", "any", "udp dst port 4789") as paths:
        for a, b in [("a1", "a2"), ("b1", "b2"), ("sensor", "cctv")]:
            lab.cmd(
                a,
                sys.executable,
                "-c",
                "import socket,sys; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); "
                "[s.sendto(b'Teras-ECMP',(sys.argv[1],p)) for p in range(41000,41064)]",
                hosts[b]["ipv4"],
            )
            ok, out = ping(lab, a, hosts[b]["ipv4"])
            check(f"vxlan-{a}-{b}", ok, out)
        for v, size in ((4, 1422), (6, 1402)):
            ok, out = ping(lab, "a1", hosts["a2"][f"ipv{v}"], v, size)
            check(f"mtu-1450-ipv{v}", ok, out)
    summary = {}
    outer = []
    for node, path in paths.items():
        text = lab.cmd(node, "tcpdump", "-nn", "-e", "-r", path)
        vnis = [int(x) for x in re.findall(r"VXLAN, .*?vni (\d+)", text)]
        summary[node] = {vni: vnis.count(vni) for vni in sorted(set(vnis))}
        outer.append(lab.cmd(node, "tcpdump", "-nn", "-r", path, "ip[2:2] = 1500"))
    save(directory / "vxlan" / "summary.json", summary)
    save(directory / "vxlan" / "mtu.json", outer)
    expected = {t["vni"] for t in lab.plan["tunnels"]}
    seen = set().union(*summary.values())
    check("vxlan-vnis", seen == expected and not summary.get(failed_spine), summary)
    packets = "\n".join(outer)
    check(
        "outer-ip-1500",
        "ICMP echo request" in packets and "ICMP6, echo request" in packets,
        "See vxlan/mtu.json for tcpdump output filtered to outer IP length 1500",
    )


HTTP = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import sys,socket
class Server(HTTPServer):
    address_family=socket.AF_INET6
    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,0)
        super().server_bind()
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(sys.argv[1].encode())
Server(('::',8080),Handler).serve_forever()
"""


def service_identity(lab, hosts, check):
    print("HTTP: on the same IPv4 and IPv6 addresses, A1 must receive a2 and B1 must receive b2.")
    servers = []
    try:
        for host in ("a2", "b2"):
            servers.append(
                lab.nodes[host].popen([sys.executable, "-c", HTTP, host], stdout=subprocess.DEVNULL)
            )
        # Wait for each local listener before using a remote failure as network
        # evidence. A fixed 0.5s sleep races Python startup under Docker load.
        deadline = time.monotonic() + 10
        for host, proc in zip(("a2", "b2"), servers):
            while lab.cmd(host, "curl", "--noproxy", "*", "--max-time", "1", "-fsS",
                          "http://127.0.0.1:8080/", check=False) != host:
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError(f"{host}: HTTP test fixture did not become ready")
                time.sleep(0.1)
        for a, b in [("a1", "a2"), ("b1", "b2")]:
            for family in ("ipv4", "ipv6"):
                addr = hosts[b][family]
                target = f"[{addr}]" if family == "ipv6" else addr
                got = lab.cmd(
                    a, "curl", "--noproxy", "*", "--max-time", "3", "-fsS", f"http://{target}:8080/"
                )
                check(f"overlap-service-{a}-{family}", got == b, {"returned": got, "expected": b})
    finally:
        for proc in servers:
            proc.terminate()
            proc.wait(timeout=5)


def verify(lab, evidence):
    hosts = {a["id"]: a for a in lab.plan["attachments"]}
    results = []
    phase = "baseline"

    def check(name, ok, detail):
        row = {"phase": phase, "test": name, "passed": bool(ok), "detail": detail}
        results.append(row)
        if not ok:
            save(evidence / "checks.json", results)
            raise AssertionError(f"{phase}/{name}: {detail}")

    def traffic(failed_spine=None):
        directory = evidence / phase
        directory.mkdir()
        print(f"{phase}: all same-tenant directions must answer IPv4 and IPv6 ping.")
        for a, source in hosts.items():
            for b, target in hosts.items():
                if a != b and source["tenant"] == target["tenant"]:
                    for v in (4, 6):
                        ok, out = ping(lab, a, target[f"ipv{v}"], v)
                        check(f"{a}-{b}-ipv{v}", ok, out)
        vxlan_capture(lab, directory, hosts, check, failed_spine)
        service_identity(lab, hosts, check)
        isolation(lab, directory, hosts, check)
        save(evidence / "checks.json", results)
        print(f"PASS {phase} ({len(results)} cumulative checks)")

    def convergence(label, links, start):
        down = [link["id"] for link in links]
        expected = expected_fabric(lab.plan, down)
        attempts = []
        while True:
            good, out = ping(lab, "a1", hosts["a2"]["ipv4"], count=1)
            actual = read_fabric(lab)
            elapsed = round(time.monotonic() - start, 3)
            attempts.append(
                {
                    "elapsed_s": elapsed,
                    "success": good,
                    "output": out,
                    "fabric_ready": actual == expected,
                }
            )
            if (good and actual == expected) or elapsed >= 60:
                break
            time.sleep(0.2)
        detail = {
            "links_down": down,
            "probe_attempts": attempts,
            "failed_probes": sum(not a["success"] for a in attempts),
            "observed_s": elapsed,
            "expected": expected,
            "actual": actual,
        }
        check(label, good and actual == expected and elapsed <= 60, detail)
        print(f"PASS {label} observed after {elapsed}s, failed probes: {detail['failed_probes']}")

    faults = [("link-1", [link for link in lab.plan["links"] if link["id"] == 1])]
    for spine in lab.plan["spines"]:
        faults.append((f"spine-{spine}", [l for l in lab.plan["links"] if l["spine"] == spine]))

    try:
        traffic()
        for label, links in faults:
            phase = f"down-{label}"
            print(
                f"{phase}: only surviving shortest paths, correct FULL peers and working traffic within 60s."
            )
            try:
                start = time.monotonic()
                for link in links:
                    lab.cmd(link["spine"], "ip", "link", "set", link["spine_port"], "down")
                convergence("failover-" + label, links, start)
                traffic(links[0]["spine"] if len(links) > 1 else None)
            finally:
                start = time.monotonic()
                for link in links:
                    lab.cmd(link["spine"], "ip", "link", "set", link["spine_port"], "up")
            phase = f"restored-{label}"
            print(
                f"{phase}: restore all FULL peers and both equal-cost paths on all routes within 60s."
            )
            convergence("restore-" + label, [], start)
            traffic()
        check(
            "final-fabric",
            read_fabric(lab) == expected_fabric(lab.plan),
            "Final OSPF and ECMP recheck",
        )
        save(evidence / "final-state.json", lab.state())
    finally:
        save(evidence / "checks.json", results)
    print(f"PASS {len(results)} live checks; see {evidence}")
