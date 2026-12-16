#!/usr/bin/env python3
"""C2 development lab: isolated Mininet nodes, FRR and independent OVS instances.

Run as root in a dedicated privileged Linux lab container. No global OVS or FRR
service is used; each leaf gets its own DB, daemon and network namespace.
"""

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import yaml

from overlays.config import access_commands, bridge_commands, tunnel_commands
from topology.model import (
    TENANT_MTU,
    UNDERLAY_MTU,
    compile_plan,
    ospf_config,
    zebra_config,
)
from topology.routing import expected_fabric, read_fabric


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, **kw)


def load_plan(path):
    # The exact file must pass the team's existing validation before writes.
    run([sys.executable, str(ROOT / "automation/validate.py"), str(path)])
    return compile_plan(yaml.safe_load(path.read_text()))


class Lab:
    def __init__(self, plan):
        self.plan = plan
        self.net = None
        self.nodes = {}
        self.processes = []
        self.temp = pathlib.Path(tempfile.mkdtemp(prefix="teras-c2-", dir="/tmp"))
        self.temp.chmod(0o755)

    def cmd(self, node, *args, check=True):
        p = self.nodes[node].popen(
            list(map(str, args)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        try:
            out, _ = p.communicate(timeout=25)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise
        if check and p.returncode:
            raise RuntimeError(f"{node}: {args}: {out}")
        return out

    def spawn(self, node, args, log, env=None):
        with open(log, "w") as f:
            p = self.nodes[node].popen(args, stdout=f, stderr=subprocess.STDOUT, env=env)
        self.processes.append(p)
        return p

    def wait_socket(self, path, p):
        for _ in range(100):
            if p.poll() is not None:
                raise RuntimeError(f"daemon stopped before {path}; see {self.temp}")
            if path.exists():
                return
            time.sleep(0.1)
        raise RuntimeError(f"Timed out waiting for {path}")

    def ovs(self, node, *args):
        return self.cmd(
            node, "ovs-vsctl", f"--db=unix:{self.temp / node / 'db.sock'}", "--timeout=10", *args
        )

    def vty(self, node, *args):
        return self.cmd(node, "vtysh", "--vty_socket", self.temp / node / "frr", *args)

    def add_link(self, a, b, pa, pb, up=True, endpoint_mac=None):
        options = {"addr2": endpoint_mac} if endpoint_mac is not None else {}
        self.net.addLink(self.nodes[a], self.nodes[b], intfName1=pa, intfName2=pb,
                         params1={"up": up}, params2={"up": up}, **options)
        for n, p in ((a, pa), (b, pb)):
            self.cmd(n, "ip", "link", "set", p, "up" if up else "down")

    def start(self, overlays=True, policy_stage=None, endpoint_macs=None):
        from mininet.net import Mininet
        from mininet.node import Host

        self.net = Mininet(controller=None, build=False, autoSetMacs=False)
        for n in list(self.plan["devices"]) + (
            [a["id"] for a in self.plan["attachments"]] if overlays else []
        ):
            self.nodes[n] = self.net.addHost(n, cls=Host, ip=None, inNamespace=True)
            self.cmd(n, "ip", "link", "set", "lo", "up")
        for l in self.plan["links"]:
            self.add_link(l["leaf"], l["spine"], l["leaf_port"], l["spine_port"])
            for role in ("leaf", "spine"):
                n, p = l[role], l[role + "_port"]
                self.cmd(n, "ip", "link", "set", p, "mtu", UNDERLAY_MTU)
                self.cmd(n, "ip", "addr", "add", l[role + "_ip"], "dev", p)
        for n, d in self.plan["devices"].items():
            self.cmd(n, "sysctl", "-qw", "net.ipv4.ip_forward=1")
            self.cmd(n, "sysctl", "-qw", "net.ipv4.conf.all.rp_filter=0")
            self.cmd(n, "sysctl", "-qw", "net.ipv4.conf.default.rp_filter=0")
            for l in self.plan["links"]:
                for role in ("leaf", "spine"):
                    if l[role] == n:
                        self.cmd(
                            n, "sysctl", "-qw", f"net.ipv4.conf.{l[role + '_port']}.rp_filter=0"
                        )
            if "loopback" in d:
                self.cmd(n, "ip", "addr", "add", d["loopback"] + "/32", "dev", "lo")
            self.start_frr(n)
        self.wait_routes()
        if overlays:
            for n in self.plan["leaves"]:
                self.start_ovs(n)
            for t in self.plan["tunnels"]:
                n = t["local"]
                port = t["port"]

                for command in tunnel_commands(t):
                    self.cmd(n, *command)
                self.cmd(n, "sysctl", "-qw", f"net.ipv6.conf.{port}.disable_ipv6=1")

                self.cmd(n, "ip", "link", "set", port, "mtu", TENANT_MTU)

                self.cmd(n, "ip", "link", "set", port, "up")

                for c in access_commands(port, t["vlan"]):
                    self.ovs(n, *c)

            for a in self.plan["attachments"]:
                leaf, host, port = a["leaf"], a["id"], a["port"]
                gated = policy_stage is not None and host == self.plan["stage"]
                self.add_link(leaf, host, port, "eth0", up=not gated,
                              endpoint_mac=(endpoint_macs or {}).get(host))
                self.cmd(host, "ip", "link", "set", "eth0", "mtu", TENANT_MTU)
                self.cmd(host, "ethtool", "-K", "eth0", "tx", "off")
                self.cmd(leaf, "ip", "link", "set", port, "mtu", TENANT_MTU)
                self.cmd(leaf, "sysctl", "-qw", f"net.ipv6.conf.{port}.disable_ipv6=1")
                # C3 owns the policy stage. A temporary transparent two-port
                # development bridge is deliberately separate from tenant OVS.
                if host == self.plan["stage"]:
                    self.cmd(
                        leaf,
                        "ip",
                        "link",
                        "add",
                        "policy-out",
                        "type",
                        "veth",
                        "peer",
                        "name",
                        "fabric-in",
                    )
                    for p in ("policy-out", "fabric-in"):
                        self.cmd(leaf, "sysctl", "-qw", f"net.ipv6.conf.{p}.disable_ipv6=1")
                        self.cmd(leaf, "ip", "link", "set", p, "mtu", TENANT_MTU)
                        self.cmd(leaf, "ip", "link", "set", p, "up")
                    for command in bridge_commands("br-policy"):
                        self.ovs(leaf, *command)
                    for p in (port, "policy-out"):
                        self.ovs(leaf, "--may-exist", "add-port", "br-policy", p)
                    port = "fabric-in"
                for c in access_commands(port, a["vlan"]):
                    self.ovs(leaf, *c)
                self.cmd(host, "ip", "addr", "add", a["ipv4_cidr"], "dev", "eth0")
                self.cmd(host, "ip", "-6", "addr", "add", a["ipv6_cidr"], "dev", "eth0")
            for n in self.plan["leaves"]:
                for bridge in (
                    ["br-tenant", "br-policy"]
                    if n
                    == next(
                        a["leaf"] for a in self.plan["attachments"] if a["id"] == self.plan["stage"]
                    )
                    else ["br-tenant"]
                ):
                    # No L3 endpoint on tenant switching bridges.
                    self.cmd(n, "sysctl", "-qw", f"net.ipv6.conf.{bridge}.disable_ipv6=1")
                    self.cmd(n, "ip", "link", "set", bridge, "up")
            for t in self.plan["tunnels"]:
                ofport = self.ovs(t["local"], "get", "Interface", t["port"], "ofport").strip()
                if not ofport.isdigit() or int(ofport) <= 0:
                    raise RuntimeError(f"VXLAN port not operational: {t}")
            time.sleep(2)
            # Optional C3 admission hook. Default C2 debug behavior is unchanged.
            # A1 is still administratively down; install/readback precede admission.
            if policy_stage is not None:
                policy_stage.prepare(self)

    def start_frr(self, n):
        d = self.temp / n / "frr"
        d.mkdir(parents=True)
        shutil.chown(d, "frr", "frr")
        d.chmod(0o775)
        (d / "zebra.conf").write_text(zebra_config(n))
        (d / "ospfd.conf").write_text(ospf_config(self.plan, n))
        for daemon in ("zebra", "ospfd"):
            cfg = d / (daemon + ".conf")
            shutil.chown(cfg, "frr", "frr")
            exe = pathlib.Path("/usr/lib/frr") / daemon
            p = self.spawn(
                n,
                [
                    str(exe),
                    "-f",
                    str(cfg),
                    "-i",
                    str(d / (daemon + ".pid")),
                    "-z",
                    str(d / "zserv.api"),
                    "--vty_socket",
                    str(d),
                    "-A",
                    "127.0.0.1",
                ],
                d / (daemon + ".log"),
            )
            self.wait_socket(d / (daemon + ".vty"), p)
            if daemon == "zebra":
                self.wait_socket(d / "zserv.api", p)

    def start_ovs(self, n):
        d = self.temp / n
        db = d / "conf.db"
        self.cmd(n, "ovsdb-tool", "create", db, "/usr/share/openvswitch/vswitch.ovsschema")
        env = dict(os.environ, OVS_RUNDIR=str(d), OVS_LOGDIR=str(d), OVS_DBDIR=str(d))
        p = self.spawn(
            n,
            [
                "ovsdb-server",
                str(db),
                f"--remote=punix:{d / 'db.sock'}",
                f"--pidfile={d / 'ovsdb.pid'}",
                f"--unixctl={d / 'ovsdb.ctl'}",
            ],
            d / "ovsdb.log",
            env,
        )
        self.wait_socket(d / "db.sock", p)
        self.ovs(n, "--no-wait", "init")
        p = self.spawn(
            n,
            [
                "ovs-vswitchd",
                f"unix:{d / 'db.sock'}",
                f"--pidfile={d / 'ovs.pid'}",
                f"--unixctl={d / 'ovs.ctl'}",
            ],
            d / "ovs.log",
            env,
        )
        self.wait_socket(d / "ovs.ctl", p)
        for command in bridge_commands():
            self.ovs(n, *command)

    def wait_routes(self, down=(), timeout=60):
        expected = expected_fabric(self.plan, down)
        deadline = time.monotonic() + timeout
        while True:
            actual = read_fabric(self)
            if actual == expected:
                return actual
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"OSPF/Linux mismatch after {timeout}s: expected {expected}, got {actual}"
                )
            time.sleep(0.5)

    def state(self):
        return {
            n: {
                "namespace": self.cmd(n, "readlink", "/proc/self/ns/net").strip(),
                "addresses": json.loads(self.cmd(n, "ip", "-j", "addr")),
                "links": self.cmd(n, "ip", "-d", "link"),
                "nexthops": json.loads(self.cmd(n, "ip", "-j", "nexthop", "show")),
                "routes": json.loads(self.cmd(n, "ip", "-j", "route")),
                "ospf": self.vty(n, "-c", "show ip ospf neighbor"),
                "frr": self.vty(n, "-c", "show running-config"),
                "ospf_routes": self.vty(n, "-c", "show ip route ospf"),
                "ovs": self.ovs(n, "show")
                if n in self.plan["leaves"] and (self.temp / n / "db.sock").exists()
                else None,
            }
            for n in self.plan["devices"]
        }

    def close(self):
        for p in reversed(self.processes):
            if p.poll() is None:
                p.terminate()
        for p in reversed(self.processes):
            try:
                p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        if self.net:
            self.net.stop()
        # Retain daemon logs for debugging, copied before cleanup by caller.


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["plan", "smoke", "test", "cli"])
    parser.add_argument("--intent", type=pathlib.Path, default=ROOT / "intent/teras-hub.yaml")
    parser.add_argument("--evidence", type=pathlib.Path, default=ROOT / "evidence/c2/live")
    args = parser.parse_args()
    plan = load_plan(args.intent)
    if args.mode == "plan":
        print(json.dumps(plan, indent=2))
        return
    if os.geteuid() != 0:
        raise SystemExit("Run inside dedicated privileged Linux lab container as root.")
    args.evidence = args.evidence.resolve()
    args.evidence.mkdir(parents=True, exist_ok=True)
    if any(args.evidence.iterdir()):
        raise SystemExit(
            f"Choose an empty --evidence directory to preserve prior runs: {args.evidence}"
        )
    lab = Lab(plan)
    try:
        lab.start(overlays=args.mode != "smoke")
        (args.evidence / "state.json").write_text(json.dumps(lab.state(), indent=2))
        from topology.verify import smoke, verify

        smoke(lab, args.evidence)
        if args.mode == "test":
            verify(lab, args.evidence)
        if args.mode == "cli":
            from mininet.cli import CLI

            print("Development only: A1 policy stage is transparent pending C3.")
            CLI(lab.net)
    except Exception:
        import traceback

        (args.evidence / "error.txt").write_text(traceback.format_exc())
        raise
    finally:
        lab.close()
        logs = args.evidence / "daemon-logs"
        for path in lab.temp.rglob("*.log"):
            dest = logs / path.relative_to(lab.temp)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        shutil.rmtree(lab.temp, ignore_errors=True)


if __name__ == "__main__":
    main()
