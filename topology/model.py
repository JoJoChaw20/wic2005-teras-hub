"""Pure C2 plan derived from the existing C1 intent (no network side effects)."""

from ipaddress import ip_network

UNDERLAY_MTU = 1500
TENANT_MTU = 1450
HELLO = 1
DEAD = 3


def compile_plan(intent):
    devices = {d["name"]: dict(d) for d in intent["devices"]}
    tenants = {t["id"]: t for t in intent["tenants"]}
    leaves = sorted(n for n, d in devices.items() if d["role"] == "leaf")
    spines = sorted(n for n, d in devices.items() if d["role"] == "spine")
    if (len(leaves), len(spines)) != (3, 2):
        raise ValueError("This C2 adapter supports the finalized 3-leaf/2-spine layout")
    links = []
    used = set()
    for l in sorted(intent["links"], key=lambda x: x["id"]):
        leaf, spine = l["leaf"], l["spine"]
        net = ip_network(l["subnet"])
        if net.prefixlen != 30 or (leaf, spine) in used:
            raise ValueError("Invalid or duplicate point-to-point link")
        used.add((leaf, spine))
        ips = list(net.hosts())
        links.append(
            dict(
                l,
                leaf_port=f"eth{spines.index(spine) + 1}",
                spine_port=f"eth{leaves.index(leaf) + 1}",
                leaf_ip=f"{ips[0]}/30",
                spine_ip=f"{ips[1]}/30",
            )
        )
    if used != {(l, s) for l in leaves for s in spines}:
        raise ValueError("Fabric must connect every leaf to both spines")
    attachments = []
    for a in intent["attachments"]:
        t = tenants[a["tenant"]]
        attachments.append(
            dict(
                a,
                vlan=t["vlan"],
                vni=t["vni"],
                ipv4_cidr=f"{a['ipv4']}/{ip_network(t['ipv4_subnet']).prefixlen}",
                ipv6_cidr=f"{a['ipv6']}/{ip_network(t['ipv6_prefix']).prefixlen}",
            )
        )
    tunnels = []
    for tid, t in tenants.items():
        members = sorted({a["leaf"] for a in attachments if a["tenant"] == tid})
        # No multi-peer flood loops: this implementation deliberately supports the
        # finalized two-leaf tenant overlays. Expanding requires a new adapter.
        if len(members) != 2:
            raise ValueError(f"{tid}: exactly two participating leaves required")
        for local, remote in (members, members[::-1]):
            tunnels.append(
                {
                    "tenant": tid,
                    "local": local,
                    "remote": remote,
                    "local_ip": devices[local]["loopback"],
                    "remote_ip": devices[remote]["loopback"],
                    "vlan": t["vlan"],
                    "vni": t["vni"],
                    "port": f"vx{t['vni']}",
                }
            )
    # Spine router IDs use their first actual routed address; no extra allocation.
    for name, d in devices.items():
        d["router_id"] = d.get("loopback") or next(
            x["spine_ip"].split("/")[0] for x in links if x["spine"] == name
        )
    return {
        "devices": devices,
        "links": links,
        "attachments": attachments,
        "tunnels": tunnels,
        "leaves": leaves,
        "spines": spines,
        "stage": intent["policy"]["stage"],
    }


def zebra_config(name):
    # Retire unused groups promptly after a link loss. FRR 8.4.4 on WSL2
    # can otherwise reuse an nhid that Linux pruned to just one member.
    return f"hostname {name}\nzebra nexthop-group keep 1\n"


def ospf_config(plan, name):
    d = plan["devices"][name]
    lines = [
        f"hostname {name}",
        "!",
        "router ospf",
        f" ospf router-id {d['router_id']}",
        " maximum-paths 2",
        " passive-interface default",
    ]
    ports = []
    for link in plan["links"]:
        for role in ("leaf", "spine"):
            if link[role] == name:
                port = link[role + "_port"]
                ports.append(port)
                lines += [f" network {link['subnet']} area 0.0.0.0"]
    if "loopback" in d:
        lines.append(f" network {d['loopback']}/32 area 0.0.0.0")
    lines.append("!")
    for port in ports:
        lines.extend(
            [
                f"interface {port}",
                " no ip ospf passive",
                " ip ospf network point-to-point",
                " ip ospf cost 10",
                f" ip ospf hello-interval {HELLO}",
                f" ip ospf dead-interval {DEAD}",
                "!",
            ]
        )
    return "\n".join(lines) + "\n"
