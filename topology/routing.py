"""Compare Linux forwarding paths and live OSPF peers with the C1 wiring."""


def active_paths(route, nexthops):
    """Return (interface, gateway, weight) for usable IPv4 next hops.

    Resolve nhid first. After a link loss, the kernel may have pruned the
    group even when FRR still reports both members in its routing table.
    """

    def usable(entry):
        return not {"dead", "linkdown", "unresolved"}.intersection(entry.get("flags", []))

    if not usable(route):
        return []
    if "nhid" in route:
        entries = {entry["id"]: entry for entry in nexthops}
        root = entries.get(route["nhid"], {})
        if not usable(root):
            return []
        if "group" in root:
            hops = [
                (entries.get(member["id"], {}), member.get("weight", 1)) for member in root["group"]
            ]
        else:
            hops = [(root, 1)]
    else:
        hops = [(hop, hop.get("weight", 1)) for hop in route.get("nexthops", [route])]
    return sorted(
        (hop["dev"], hop["gateway"], weight)
        for hop, weight in hops
        if usable(hop) and "dev" in hop and "gateway" in hop
    )


def expected_fabric(plan, down=()):
    """A shortest path uses a spine with live links to BOTH leaves."""
    peers = {node: [] for node in plan["devices"]}
    uplinks = {leaf: {} for leaf in plan["leaves"]}
    for link in plan["links"]:
        if link["id"] in down:
            continue
        leaf, spine = link["leaf"], link["spine"]
        for node, remote in ((leaf, spine), (spine, leaf)):
            peers[node].append(plan["devices"][remote]["router_id"])
        uplinks[leaf][spine] = (link["leaf_port"], link["spine_ip"].split("/")[0], 1)

    paths = {}
    for leaf, local in uplinks.items():
        for peer, remote in uplinks.items():
            if leaf != peer:
                paths[f"{leaf}-{peer}"] = sorted(local[s] for s in local.keys() & remote.keys())
    return {"full": {n: sorted(ids) for n, ids in peers.items()}, "paths": paths}


def read_fabric(lab):
    """Read all five OSPF views and all six directed VTEP routes."""
    import json

    full = {}
    paths = {}
    for node in lab.plan["devices"]:
        data = json.loads(lab.vty(node, "-c", "show ip ospf neighbor json"))
        full[node] = sorted(
            rid
            for rid, rows in data["neighbors"].items()
            for row in rows
            if row["converged"] == "Full"
        )
    for leaf in lab.plan["leaves"]:
        routes = json.loads(lab.cmd(leaf, "ip", "-j", "route", "show"))
        nh = json.loads(lab.cmd(leaf, "ip", "-j", "nexthop", "show"))
        for peer in lab.plan["leaves"]:
            if peer == leaf:
                continue
            dest = lab.plan["devices"][peer]["loopback"]
            matches = [r for r in routes if r.get("dst") in (dest, dest + "/32")]
            paths[f"{leaf}-{peer}"] = (
                active_paths(matches[0], nh)
                if len(matches) == 1 and matches[0].get("protocol") == "ospf"
                else []
            )
    return {"full": full, "paths": paths}
