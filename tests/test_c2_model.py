import copy
import pathlib
import unittest

import yaml

from overlays.config import access_commands, tunnel_commands
from topology.model import compile_plan, ospf_config, zebra_config
from topology.routing import active_paths, expected_fabric

ROOT = pathlib.Path(__file__).resolve().parents[1]


class C2PlanTest(unittest.TestCase):
    def setUp(self):
        self.intent = yaml.safe_load((ROOT / "intent/teras-hub.yaml").read_text())
        self.plan = compile_plan(self.intent)

    def test_counts(self):
        self.assertEqual(
            (
                len(self.plan["devices"]),
                len(self.plan["links"]),
                len(self.plan["attachments"]),
                len(self.plan["tunnels"]),
            ),
            (5, 6, 7, 6),
        )

    def test_addresses(self):
        self.assertEqual(self.plan["links"][0]["leaf_ip"], "10.3.0.1/30")
        self.assertEqual(self.plan["links"][-1]["spine_ip"], "10.3.0.22/30")
        a = {x["id"]: x for x in self.plan["attachments"]}
        self.assertEqual(a["a1"]["ipv4_cidr"], a["b1"]["ipv4_cidr"])
        self.assertEqual(a["a1"]["ipv6_cidr"], a["b1"]["ipv6_cidr"])
        self.assertNotEqual(a["a1"]["vni"], a["b1"]["vni"])

    def test_tunnel_pairs(self):
        got = {(x["local"], x["remote"], x["vni"], x["vlan"]) for x in self.plan["tunnels"]}
        self.assertEqual(
            got,
            {
                ("l1", "l2", 100, 10),
                ("l2", "l1", 100, 10),
                ("l1", "l2", 200, 20),
                ("l2", "l1", 200, 20),
                ("l1", "l3", 300, 30),
                ("l3", "l1", 300, 30),
            },
        )
        for tunnel in self.plan["tunnels"]:
            commands = tunnel_commands(tunnel)
            command = commands[0]
            self.assertEqual(command[:4], ["ip", "link", "add", tunnel["port"]])
            for key, value in [
                ("id", tunnel["vni"]),
                ("local", tunnel["local_ip"]),
                ("remote", tunnel["remote_ip"]),
                ("dstport", "4789"),
            ]:
                self.assertEqual(command[command.index(key) + 1], value)
            self.assertIn("nolearning", command)
            self.assertIn(
                f"tag={tunnel['vlan']}", access_commands(tunnel["port"], tunnel["vlan"])[0]
            )

    def test_nexthop_groups(self):
        a = {"id": 18, "dev": "eth2", "gateway": "10.3.0.6"}
        b = {"id": 24, "dev": "eth1", "gateway": "10.3.0.2"}
        group = {"id": 25, "group": [{"id": 18}, {"id": 24}]}
        expected = [("eth1", "10.3.0.2", 1), ("eth2", "10.3.0.6", 1)]
        self.assertEqual(active_paths({"nhid": 25}, [a, b, group]), expected)
        self.assertEqual(active_paths({"nexthops": [a, b]}, []), expected)
        self.assertEqual(active_paths(a, []), expected[1:])
        self.assertEqual(active_paths({"nhid": 25}, [a, b]), [])
        self.assertEqual(
            active_paths({"nhid": 25}, [a, dict(b, flags=["linkdown"]), group]), expected[1:]
        )
        group["group"].pop()
        self.assertEqual(active_paths({"nhid": 25}, [a, b, group]), expected[1:])

    def test_fault_expectations(self):
        healthy = expected_fabric(self.plan)
        self.assertEqual(len(healthy["paths"]), 6)
        self.assertEqual(healthy["full"]["l1"], ["10.3.0.2", "10.3.0.6"])
        link = expected_fabric(self.plan, [1])
        self.assertEqual(link["paths"]["l1-l2"], [("eth2", "10.3.0.6", 1)])
        self.assertEqual(link["paths"]["l2-l1"], [("eth2", "10.3.0.14", 1)])
        self.assertEqual(link["paths"]["l2-l3"], healthy["paths"]["l2-l3"])
        for down, spine, port in [([1, 3, 5], "s1", "eth2"), ([2, 4, 6], "s2", "eth1")]:
            result = expected_fabric(self.plan, down)
            self.assertEqual(result["full"][spine], [])
            self.assertTrue(all(len(p) == 1 and p[0][0] == port for p in result["paths"].values()))

    def test_ospf(self):
        for n in self.plan["devices"]:
            self.assertIn("zebra nexthop-group keep 1", zebra_config(n))
            config = ospf_config(self.plan, n)
            self.assertIn("no ip ospf passive", config)
            self.assertIn("maximum-paths 2", config)
            self.assertIn("ip ospf hello-interval 1", config)
            self.assertIn("ip ospf dead-interval 3", config)
            self.assertIn("passive-interface default", config)
        self.assertIn("network 10.3.0.101/32 area 0.0.0.0", ospf_config(self.plan, "l1"))

    def test_missing_link(self):
        bad = copy.deepcopy(self.intent)
        bad["links"].pop()
        with self.assertRaises(ValueError):
            compile_plan(bad)

    def test_unsupported_tenant_layout(self):
        bad = copy.deepcopy(self.intent)
        next(a for a in bad["attachments"] if a["id"] == "a2")["leaf"] = "l1"
        with self.assertRaises(ValueError):
            compile_plan(bad)

    def test_access_is_untagged(self):
        self.assertIn("vlan_mode=access", access_commands("eth3", 10)[0])


if __name__ == "__main__":
    unittest.main()
