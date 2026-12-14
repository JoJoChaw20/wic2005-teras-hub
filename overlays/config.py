"""Bounded OVS and Linux VXLAN commands for the C2 namespaces."""


def bridge_commands(name="br-tenant"):
    return [
        [
            "--may-exist",
            "add-br",
            name,
            "--",
            "set",
            "Bridge",
            name,
            "datapath_type=netdev",
            "fail_mode=standalone",
            "protocols=OpenFlow13",
        ]
    ]


def access_commands(port, vlan):
    # Tag the port in the same OVS transaction that attaches it.
    return [
        [
            "--may-exist",
            "add-port",
            "br-tenant",
            port,
            "--",
            "set",
            "Port",
            port,
            f"tag={vlan}",
            "vlan_mode=access",
            "trunks=[]",
        ]
    ]


def tunnel_commands(t):
    # A native VXLAN device appears as a system interface to userspace OVS.
    return [
        [
            "ip",
            "link",
            "add",
            t["port"],
            "type",
            "vxlan",
            "id",
            t["vni"],
            "local",
            t["local_ip"],
            "remote",
            t["remote_ip"],
            "dstport",
            "4789",
            "nolearning",
        ]
    ]
