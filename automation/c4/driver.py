"""Device adapters: bounded reads and writes on the C2 lab namespaces.

All reads and writes go through C2's scoped helpers (lab.cmd / lab.ovs / lab.vty),
so C4 never touches a global FRR or OVS socket. Every write is recorded in
``self.writes``; a read-only call must leave that list unchanged.
"""
import json
import re
import tempfile
import time
from ipaddress import IPv6Address
from pathlib import Path

from comparison.backends import openflow
from automation.c4.model import parse_stanzas

VXLAN_RE = re.compile(r"^\d+:\s+(vx\d+)[:@]")


class WriteError(RuntimeError):
    """A device rejected a write."""


def _json(text):
    # iproute2 can print an informational line on stderr before the JSON array.
    start = text.find("[")
    if start < 0:
        raise ValueError(f"no JSON in output: {text.strip()[:200]}")
    return json.loads(text[start:])


def _ovsdb(value):
    if isinstance(value, list) and value and value[0] == "set":
        items = value[1]
        return None if not items else (items[0] if len(items) == 1 else sorted(items))
    return value


def negate(line):
    return line[3:] if line.startswith("no ") else "no " + line


def linklocal(mac):
    octets = bytearray.fromhex(mac.replace(":", ""))
    octets[0] ^= 2
    interface_id = int.from_bytes(octets[:3] + b"\xff\xfe" + octets[3:], "big")
    return str(IPv6Address(int(IPv6Address("fe80::")) | interface_id))


class LabDriver:
    def __init__(self, lab, fail_kind=None):
        self.lab = lab
        self.writes = []
        # Test-only fault injection, set from the CLI and shown in GET /state.
        self.fail_kind = fail_kind
        self._seen = {}
        self.delay = 0

    # ------------------------------------------------------------------ helpers
    def inject(self, fail_kind):
        """Arm one test failure, e.g. "flows" or "admission:2"."""
        self.fail_kind, self._seen = fail_kind, {}

    def slow_down(self, seconds):
        """Test-only: the next write waits this long first, so an apply holds the lock."""
        self.delay = seconds

    def _record(self, kind, device, argv):
        """Count one write; raise instead if a test failure is armed for it."""
        argv = list(map(str, argv))
        if self.delay:
            seconds, self.delay = self.delay, 0
            time.sleep(seconds)
        if self.fail_kind and self.fail_kind.split(":")[0] == kind:
            # Test-only: "KIND" fails the first write of KIND, "KIND:N" the Nth. Fires once.
            _, _, nth = self.fail_kind.partition(":")
            self._seen[kind] = self._seen.get(kind, 0) + 1
            if self._seen[kind] == int(nth or 1):
                self.fail_kind = None
                self.writes.append(dict(at=time.time(), device=device, argv=argv,
                                        injected_failure=True))
                raise WriteError(f"injected test failure on {kind} write #{nth or 1}")
        self.writes.append(dict(at=time.time(), device=device, argv=argv))

    def _write(self, kind, device, *argv, via="cmd"):
        self._record(kind, device, argv)
        try:
            if via == "ovs":
                return self.lab.ovs(device, *argv)
            if via == "vty":
                return self.lab.vty(device, *argv)
            return self.lab.cmd(device, *argv)
        except Exception as error:  # noqa: BLE001 - surfaced as a device write failure
            raise WriteError(str(error)[:500]) from None

    def _ovs_running(self, device):
        return (self.lab.temp / device / "db.sock").exists()

    def _ofctl(self, device, *args, check=True):
        return self.lab.cmd(device, "ovs-ofctl", "-O", "OpenFlow13", "--timeout=10", *args,
                            check=check)

    def _socket(self, device, bridge):
        return f"unix:{self.lab.temp}/{device}/{bridge}.mgmt"

    # -------------------------------------------------------------------- reads
    def sysctl_get(self, device, name):
        out = self.lab.cmd(device, "sysctl", "-n", name, check=False).strip()
        return out if re.fullmatch(r"-?\d+", out) else None

    def iface_get(self, device, ifname):
        out = self.lab.cmd(device, "ip", "-j", "addr", "show", "dev", ifname, check=False)
        try:
            data = _json(out)
        except ValueError:
            return None
        if not data:
            return None
        link = data[0]
        ipv4 = sorted(f"{a['local']}/{a['prefixlen']}" for a in link.get("addr_info", [])
                      if a.get("family") == "inet" and a.get("scope") == "global")
        off = self.sysctl_get(device, f"net.ipv6.conf.{ifname}.disable_ipv6")
        return {"mtu": link["mtu"], "up": "UP" in link.get("flags", []), "ipv4": ipv4,
                "ipv6_off": None if off is None else off == "1"}

    def ospf_get(self, device):
        return parse_stanzas(self.lab.vty(device, "-c", "show running-config"))

    def bridges_get(self, device):
        if not self._ovs_running(device):
            return {}
        data = json.loads(self.lab.ovs(device, "--format=json",
                                       "--columns=name,datapath_type,fail_mode,protocols",
                                       "list", "Bridge"))
        return {row[0]: {"datapath_type": _ovsdb(row[1]) or None, "fail_mode": _ovsdb(row[2]),
                         "protocols": _ovsdb(row[3])} for row in data["data"]}

    def ports_get(self, device):
        if not self._ovs_running(device):
            return {}
        rows = json.loads(self.lab.ovs(device, "--format=json", "--columns=name,tag,vlan_mode",
                                       "list", "Port"))["data"]
        bridges = self.lab.ovs(device, "list-br").split()
        owner = {}
        for bridge in bridges:
            for port in self.lab.ovs(device, "list-ports", bridge).split():
                owner[port] = bridge
        ofport = {row[0]: _ovsdb(row[1]) for row in json.loads(self.lab.ovs(
            device, "--format=json", "--columns=name,ofport", "list", "Interface"))["data"]}
        # "attached": OVS bound the port to a live netdev (ofport > 0), as C2 checks.
        return {row[0]: {"bridge": owner.get(row[0]), "tag": _ovsdb(row[1]),
                         "vlan_mode": _ovsdb(row[2]),
                         "attached": isinstance(ofport.get(row[0]), int) and ofport[row[0]] > 0}
                for row in rows if row[0] not in bridges}

    def vxlan_get(self, device):
        # Text output: Ubuntu's iproute2 6.1 prints invalid JSON for VXLAN details.
        out = self.lab.cmd(device, "ip", "-d", "link", "show", "type", "vxlan", check=False)
        result, current = {}, None
        for line in out.splitlines():
            match = VXLAN_RE.match(line)
            if match:
                current = match.group(1)
                continue
            words = line.split()
            if current and words[:1] == ["vxlan"]:
                def after(word):
                    return words[words.index(word) + 1] if word in words else None
                result[current] = {"vni": int(after("id")), "local": after("local"),
                                   "remote": after("remote"),
                                   "dstport": int(after("dstport") or 0),
                                   "learning": "nolearning" not in words}
                current = None
        return result

    def veth_get(self, device, name):
        out = self.lab.cmd(device, "ip", "-j", "-d", "link", "show", "dev", name, check=False)
        try:
            data = _json(out)
        except ValueError:
            return None
        if not data or data[0].get("linkinfo", {}).get("info_kind") != "veth":
            return None
        return {"peer": data[0].get("link")}

    def ofports(self, device, names):
        result = {}
        for name in names:
            out = self.lab.ovs(device, "--if-exists", "get", "Interface", name, "ofport").strip()
            if not out.isdigit() or int(out) <= 0:
                return None
            result[name] = int(out)
        return result

    def render(self, entries, ports, *, omit_rule=None):
        lines = [openflow(e, ports, 30000 - i) for i, e in enumerate(entries) if e.rule != omit_rule]
        return lines + ["cookie=0xc300000000000000,table=0,priority=0,actions=drop"]

    def flows_get(self, device, bridge, entries, *, omit_rule=None):
        names = sorted({e.ingress for e in entries} | {e.egress for e in entries})
        named = self.render(entries, {n: n for n in names}, omit_rule=omit_rule)
        if bridge not in self.bridges_get(device):
            return {"missing": named, "extra": [], "table": []}
        table = sorted(line.strip() for line in self._ofctl(
            device, "--names", "--no-stats", "dump-flows", self._socket(device, bridge)).splitlines()
            if line.strip())
        ports = self.ofports(device, names)
        if ports is None:
            return {"missing": named, "extra": table, "table": table}
        with tempfile.TemporaryDirectory(prefix="c4-flow-read-", dir=self.lab.temp) as directory:
            path = Path(directory) / "expected.flows"
            path.write_text("\n".join(self.render(entries, ports, omit_rule=omit_rule)) + "\n")
            out = self._ofctl(device, "diff-flows", path, self._socket(device, bridge), check=False)
        missing, extra = [], []
        for line in out.splitlines():
            if line.startswith("-"):
                missing.append(line[1:].strip())
            elif line.startswith("+"):
                extra.append(line[1:].strip())
            elif line.strip():
                raise RuntimeError(f"unreadable flow diff: {line[:200]}")
        # Show ports by name so a plan is readable and independent of ofport numbers.
        number = {str(v): k for k, v in ports.items()}

        def by_name(line):
            line = re.sub(r"in_port=(\d+)", lambda m: "in_port=" + number.get(m.group(1), m.group(1)), line)
            return re.sub(r"output:(\d+)", lambda m: "output:" + number.get(m.group(1), m.group(1)), line)
        return {"missing": sorted(map(by_name, missing)), "extra": sorted(map(by_name, extra)),
                "table": table}

    def identities(self, hosts=("a1", "a2")):
        """Endpoint MAC and link-local address, read without writing to the host."""
        result = {}
        for host in hosts:
            iface = _json(self.lab.cmd(host, "ip", "-j", "addr", "show", "eth0"))[0]
            local = [a["local"] for a in iface.get("addr_info", [])
                     if a.get("scope") == "link" and a.get("family") == "inet6"]
            result[host] = dict(mac=iface["address"],
                                linklocal=local[0] if local else linklocal(iface["address"]))
        return result

    # ------------------------------------------------------------------- writes
    def sysctl_set(self, device, name, value, actual):
        if value is not None:
            self._write("sysctl", device, "sysctl", "-qw", f"{name}={value}")

    def iface_set(self, device, ifname, value, actual):
        if value is None:
            return  # interfaces are removed by the resource that created them
        actual = actual or {}
        if "mtu" in value and actual.get("mtu") != value["mtu"]:
            self._write("iface", device, "ip", "link", "set", ifname, "mtu", value["mtu"])
        if value.get("ipv6_off") is not None and actual.get("ipv6_off") != value["ipv6_off"]:
            self._write("iface", device, "sysctl", "-qw",
                        f"net.ipv6.conf.{ifname}.disable_ipv6={int(value['ipv6_off'])}")
        if "ipv4" in value:
            have, want = set(actual.get("ipv4") or []), set(value["ipv4"])
            for cidr in sorted(have - want):
                self._write("iface", device, "ip", "addr", "del", cidr, "dev", ifname)
            for cidr in sorted(want - have):
                self._write("iface", device, "ip", "addr", "add", cidr, "dev", ifname)
        if "up" in value and actual.get("up") != value["up"]:
            self._write("iface", device, "ip", "link", "set", ifname, "up" if value["up"] else "down")

    def admission_set(self, device, port, value, actual):
        up = bool(value and value.get("up"))
        self._write("admission", device, "ip", "link", "set", port, "up" if up else "down")

    def ospf_set(self, device, stanza, value, actual):
        have, want = set(actual or []), set(value or [])
        args = ["-c", "configure terminal"]
        if value is None and stanza == "router ospf":
            args += ["-c", "no router ospf"]
        else:
            args += ["-c", stanza]
            # Negate stale lines first, e.g. an old router-id or cost.
            args += [x for line in sorted(have - want) for x in ("-c", negate(line))]
            args += [x for line in sorted(want - have) for x in ("-c", line)]
            args += ["-c", "exit"]
        args += ["-c", "end"]
        out = self._write("ospf", device, *args, via="vty")
        if out and ("% " in out or "Unknown command" in out):
            raise WriteError(f"FRR rejected configuration: {out.strip()[:300]}")

    def bridge_set(self, device, bridge, value, actual):
        if value is None:
            self._write("ovs-bridge", device, "--if-exists", "del-br", bridge, via="ovs")
            return
        settings = [f"{k}={v}" for k, v in sorted(value.items()) if v is not None]
        if actual is None:
            self._write("ovs-bridge", device, "--may-exist", "add-br", bridge, "--", "set",
                        "Bridge", bridge, *settings, via="ovs")
        else:
            self._write("ovs-bridge", device, "set", "Bridge", bridge, *settings, via="ovs")

    def port_set(self, device, port, value, actual):
        if actual is not None and (value is None or actual.get("bridge") != value["bridge"]):
            self._write("ovs-port", device, "--if-exists", "del-port", port, via="ovs")
            actual = None
        if value is None:
            return
        if value.get("tag") is not None:
            access = ["--", "set", "Port", port, f"tag={value['tag']}",
                      f"vlan_mode={value['vlan_mode']}", "trunks=[]"]
        else:
            access = ["--", "clear", "Port", port, "tag", "vlan_mode", "trunks"]
        if actual is None:
            self._write("ovs-port", device, "--may-exist", "add-port", value["bridge"], port,
                        *access, via="ovs")
        else:
            self._write("ovs-port", device, *access[1:], via="ovs")

    def vxlan_set(self, device, name, value, actual):
        if actual is not None:
            self._write("vxlan", device, "ip", "link", "del", name)
        if value is not None:
            argv = ["ip", "link", "add", name, "type", "vxlan", "id", value["vni"], "local",
                    value["local"], "remote", value["remote"], "dstport", value["dstport"]]
            self._write("vxlan", device, *(argv + ([] if value["learning"] else ["nolearning"])))

    def veth_set(self, device, name, value, actual):
        if actual is not None:
            self._write("veth", device, "ip", "link", "del", name)
        if value is not None:
            self._write("veth", device, "ip", "link", "add", name, "type", "veth", "peer",
                        "name", value["peer"])

    def flows_set(self, device, bridge, entries):
        names = sorted({e.ingress for e in entries} | {e.egress for e in entries})
        ports = self.ofports(device, names)
        if ports is None:
            raise WriteError(f"policy ports not ready on {bridge}: {names}")
        path = self.lab.temp / f"c4-{device}-{bridge}.apply.flows"
        path.write_text("\n".join(self.render(entries, ports)) + "\n")
        # replace-flows only adds missing, deletes extra and fixes changed entries.
        # --bundle: OVS applies the whole batch atomically or rejects all of it.
        self._write("flows", device, "ovs-ofctl", "-O", "OpenFlow13", "--timeout=10", "--bundle",
                    "replace-flows", self._socket(device, bridge), path)

    def restore_ipv4_forward(self, desired, entry):
        device, bridge = desired.stage_leaf, "br-policy"
        if entry.rule != 10 or [item for item in desired.entries if item.rule == 10] != [entry]:
            raise WriteError("expected exactly one compiled rule 10")
        ports = self.ofports(device, [entry.ingress, entry.egress])
        if ports is None:
            raise WriteError("protected policy ports unavailable")
        flow = openflow(entry, ports, 30000 - desired.entries.index(entry))
        self._write("protected-rule-10", device, "ovs-ofctl", "-O", "OpenFlow13", "--timeout=3",
                    "--bundle", "add-flow", self._socket(device, bridge), flow)

    def flows_restore(self, device, bridge, table):
        if bridge not in self.bridges_get(device):
            return
        path = self.lab.temp / f"c4-{device}-{bridge}.rollback.flows"
        path.write_text("".join(line + "\n" for line in table))
        self._write("flows", device, "ovs-ofctl", "-O", "OpenFlow13", "--timeout=10", "--bundle",
                    "replace-flows", self._socket(device, bridge), path)
