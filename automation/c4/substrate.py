"""The parts of the lab that C4 does not configure: nodes, cables, endpoints, daemons.

``C4Lab`` reuses C2's ``Lab`` helpers (scoped cmd/ovs/vty, private sockets) but
starts only the *physical* layer: Mininet namespaces and cables with switch ports
administratively down, tenant endpoints with their own addresses, and FRR/OVS
daemons with no network configuration. Everything else is built by the C4
pipeline from the intent, so a rebuild goes through plan/apply like any change.
"""
import os
import shutil
import signal
import subprocess
from pathlib import Path

from automation.c4.deadline import operation_end, remaining
from topology.c2_lab import Lab
from topology.model import TENANT_MTU, zebra_config


class C4Lab(Lab):
    def cmd(self, node, *args, check=True):
        if operation_end.get() is None:
            return super().cmd(node, *args, check=check)
        remaining(25)
        namespace = f"/proc/{self.nodes[node].pid}/ns/net"
        child = subprocess.Popen(["nsenter", f"--net={namespace}", "--", *map(str, args)],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, start_new_session=True)
        try:
            output, _ = child.communicate(timeout=remaining(25))
        except (subprocess.TimeoutExpired, TimeoutError):
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=0.2)
            finally:
                child.stdout.close()
            raise TimeoutError("bounded namespace command timed out") from None
        allowed = (2,) if args[0] == "ovs-ofctl" and "diff-flows" in args else (1,)
        if child.returncode and (check or child.returncode not in allowed):
            raise RuntimeError(f"bounded namespace command failed on {node}: {args[0]}")
        return output

    def start_substrate(self, endpoint_macs=None):
        from mininet.net import Mininet
        from mininet.node import Host

        self.net = Mininet(controller=None, build=False, autoSetMacs=False)
        hosts = [a["id"] for a in self.plan["attachments"]]
        for n in list(self.plan["devices"]) + hosts:
            self.nodes[n] = self.net.addHost(n, cls=Host, ip=None, inNamespace=True)
            self.cmd(n, "ip", "link", "set", "lo", "up")
        for link in self.plan["links"]:
            # Cable only. C4's fabric phase sets addresses, MTU and admin state.
            self.add_link(link["leaf"], link["spine"], link["leaf_port"], link["spine_port"], up=False)
        for a in self.plan["attachments"]:
            leaf, host, port = a["leaf"], a["id"], a["port"]
            self.add_link(leaf, host, port, "eth0", up=False,
                          endpoint_mac=(endpoint_macs or {}).get(host))
            # Tenant endpoint configuration belongs to the tenant, not to C4.
            self.cmd(host, "ip", "link", "set", "eth0", "mtu", TENANT_MTU)
            self.cmd(host, "ethtool", "-K", "eth0", "tx", "off")
            self.cmd(host, "ip", "addr", "add", a["ipv4_cidr"], "dev", "eth0")
            self.cmd(host, "ip", "-6", "addr", "add", a["ipv6_cidr"], "dev", "eth0")
            self.cmd(host, "ip", "link", "set", "eth0", "up")
        for n in self.plan["devices"]:
            self.start_frr_daemons(n)
        for n in self.plan["leaves"]:
            self.start_ovs_daemons(n)

    def start_frr_daemons(self, n):
        d = self.temp / n / "frr"
        d.mkdir(parents=True)
        shutil.chown(d, "frr", "frr")
        d.chmod(0o775)
        boot = {"zebra": zebra_config(n), "ospfd": f"hostname {n}\n"}
        for daemon in ("zebra", "ospfd"):
            cfg = d / (daemon + ".conf")
            cfg.write_text(boot[daemon])
            shutil.chown(cfg, "frr", "frr")
            p = self.spawn(n, [str(Path("/usr/lib/frr") / daemon), "-f", str(cfg),
                               "-i", str(d / (daemon + ".pid")), "-z", str(d / "zserv.api"),
                               "--vty_socket", str(d), "-A", "127.0.0.1"], d / (daemon + ".log"))
            self.wait_socket(d / (daemon + ".vty"), p)
            if daemon == "zebra":
                self.wait_socket(d / "zserv.api", p)

    def start_ovs_daemons(self, n):
        d = self.temp / n
        d.mkdir(parents=True, exist_ok=True)
        db = d / "conf.db"
        self.cmd(n, "ovsdb-tool", "create", db, "/usr/share/openvswitch/vswitch.ovsschema")
        env = dict(os.environ, OVS_RUNDIR=str(d), OVS_LOGDIR=str(d), OVS_DBDIR=str(d))
        p = self.spawn(n, ["ovsdb-server", str(db), f"--remote=punix:{d / 'db.sock'}",
                           f"--pidfile={d / 'ovsdb.pid'}", f"--unixctl={d / 'ovsdb.ctl'}"],
                       d / "ovsdb.log", env)
        self.wait_socket(d / "db.sock", p)
        self.ovs(n, "--no-wait", "init")
        p = self.spawn(n, ["ovs-vswitchd", f"unix:{d / 'db.sock'}", f"--pidfile={d / 'ovs.pid'}",
                           f"--unixctl={d / 'ovs.ctl'}"], d / "ovs.log", env)
        self.wait_socket(d / "ovs.ctl", p)
