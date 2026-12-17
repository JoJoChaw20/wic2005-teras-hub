"""C4 engine and service contract tests on an in-memory fake network (no root needed).

The live behaviour against FRR/OVS/Linux is exercised by ``python3 -m automation.c4 demo``.
These tests pin the safety rules: zero writes on rejection, ADR apply order,
A1 gating, stale/lock/single-use refusals, rollback and the C5 limits.
"""
import copy
import http.client
import json
import secrets
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

import yaml

from automation.c4 import model
from automation.c4.driver import LabDriver
from automation.c4.engine import Engine, Rejected
from topology.model import compile_plan

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "intent/teras-hub.yaml"
INVALID = ROOT / "intent/examples/bad-tenant-in-management.yaml"
NO_V6 = ROOT / "automation/c4/intents/no-ipv6-service.yaml"


class FakeDriver(LabDriver):
    """Same write accounting and fault injection as LabDriver; devices are dicts."""

    def __init__(self, plan):
        super().__init__(lab=None)
        self.dev = {n: dict(sysctl={}, iface={}, ospf={}, bridges={}, ports={}, vxlan={},
                            veth={}, flows={})
                    for n in list(plan["devices"]) + [a["id"] for a in plan["attachments"]]}
        for n in plan["devices"]:
            self.dev[n]["iface"]["lo"] = {"mtu": 65536, "up": True, "ipv4": [], "ipv6_off": False}
            for name in ("net.ipv4.ip_forward",):
                self.dev[n]["sysctl"][name] = "0"
        for link in plan["links"]:
            for role in ("leaf", "spine"):
                self._phys(link[role], link[role + "_port"])
        for a in plan["attachments"]:
            self._phys(a["leaf"], a["port"])

    def _phys(self, device, name):
        self.dev[device]["iface"][name] = {"mtu": 1500, "up": False, "ipv4": [], "ipv6_off": False}
        self.dev[device]["sysctl"][f"net.ipv4.conf.{name}.rp_filter"] = "1"
        for scope in ("all", "default"):
            self.dev[device]["sysctl"][f"net.ipv4.conf.{scope}.rp_filter"] = "1"

    # reads
    def identities(self, hosts=("a1", "a2")):
        return {h: dict(mac=f"02:00:00:03:00:0{i + 1}", linklocal=f"fe80::{i + 1}")
                for i, h in enumerate(hosts)}

    def sysctl_get(self, device, name):
        if name.startswith("net.ipv6.conf."):
            iface = self.dev[device]["iface"].get(name.split(".")[3])
            return None if iface is None else str(int(iface["ipv6_off"]))
        return self.dev[device]["sysctl"].get(name)

    def iface_get(self, device, ifname):
        value = self.dev[device]["iface"].get(ifname)
        return copy.deepcopy(value)

    def ospf_get(self, device):
        return copy.deepcopy(self.dev[device]["ospf"])

    def bridges_get(self, device):
        return copy.deepcopy(self.dev[device]["bridges"])

    def ports_get(self, device):
        return copy.deepcopy(self.dev[device]["ports"])

    def vxlan_get(self, device):
        return copy.deepcopy(self.dev[device]["vxlan"])

    def veth_get(self, device, name):
        return copy.deepcopy(self.dev[device]["veth"].get(name))

    def _desired_lines(self, entries):
        names = sorted({e.ingress for e in entries} | {e.egress for e in entries})
        return set(self.render(entries, {n: n for n in names}))

    def flows_get(self, device, bridge, entries):
        want = self._desired_lines(entries)
        if bridge not in self.dev[device]["bridges"]:
            return {"missing": sorted(want), "extra": [], "table": []}
        have = self.dev[device]["flows"].get(bridge, set())
        return {"missing": sorted(want - have), "extra": sorted(have - want), "table": sorted(have)}

    # writes
    def sysctl_set(self, device, name, value, actual):
        self._record("sysctl", device, ["sysctl", name, value])
        self.dev[device]["sysctl"][name] = value

    def iface_set(self, device, ifname, value, actual):
        if value is None:
            return
        self._record("iface", device, ["iface", ifname, json.dumps(value)])
        iface = self.dev[device]["iface"].get(ifname)
        if iface is None:
            raise RuntimeError(f"no such device {ifname}")
        iface.update(copy.deepcopy(value))

    def admission_set(self, device, port, value, actual):
        self._record("admission", device, ["admission", port, json.dumps(value)])
        self.dev[device]["iface"][port]["up"] = bool(value and value.get("up"))

    def ospf_set(self, device, stanza, value, actual):
        self._record("ospf", device, ["ospf", stanza])
        if value is None:
            self.dev[device]["ospf"].pop(stanza, None)
        else:
            self.dev[device]["ospf"][stanza] = sorted(value)

    def _create_iface(self, device, name):
        self.dev[device]["iface"].setdefault(name, {"mtu": 1500, "up": False, "ipv4": [],
                                                    "ipv6_off": False})

    def bridge_set(self, device, bridge, value, actual):
        self._record("ovs-bridge", device, ["bridge", bridge])
        if value is None:
            self.dev[device]["bridges"].pop(bridge, None)
            self.dev[device]["iface"].pop(bridge, None)
        else:
            self.dev[device]["bridges"][bridge] = dict(value)
            self._create_iface(device, bridge)

    def port_set(self, device, port, value, actual):
        self._record("ovs-port", device, ["port", port])
        if value is None:
            self.dev[device]["ports"].pop(port, None)
        else:
            self.dev[device]["ports"][port] = dict(value)

    def vxlan_set(self, device, name, value, actual):
        self._record("vxlan", device, ["vxlan", name])
        self.dev[device]["vxlan"].pop(name, None)
        self.dev[device]["iface"].pop(name, None)
        if value is not None:
            self.dev[device]["vxlan"][name] = dict(value)
            self._create_iface(device, name)

    def veth_set(self, device, name, value, actual):
        self._record("veth", device, ["veth", name])
        if value is None:
            self.dev[device]["veth"].pop(name, None)
            return
        self.dev[device]["veth"][name] = dict(value)
        self._create_iface(device, name)
        self._create_iface(device, value["peer"])

    def flows_set(self, device, bridge, entries):
        self._record("flows", device, ["replace-flows", bridge])
        self.dev[device]["flows"][bridge] = self._desired_lines(entries)

    def flows_restore(self, device, bridge, table):
        self._record("flows", device, ["restore-flows", bridge])
        self.dev[device]["flows"][bridge] = set(table)


def make_engine(catalog=None, modes=None):
    plan = compile_plan(yaml.safe_load(BASELINE.read_text()))
    driver = FakeDriver(plan)
    cat = {"baseline": BASELINE, "invalid-example": INVALID, "no-ipv6-service": NO_V6}
    cat.update(catalog or {})
    return Engine(driver, cat, model.physical_layout(plan), modes_file=modes), driver


@unittest.skipUnless(shutil.which("yanglint"), "C1 validation needs yanglint")
class EngineTests(unittest.TestCase):
    def test_build_is_ordered_and_second_plan_empty(self):
        engine, driver = make_engine()
        plan = engine.plan("baseline")
        adds = [c for c in plan["changes"] if c["action"] != "remove"]
        self.assertEqual([c["phase"] for c in adds], sorted(c["phase"] for c in adds))
        op = engine.apply(plan["id"])
        self.assertEqual(op["status"], "succeeded", op["steps"][-1])
        again = engine.plan("baseline")
        self.assertEqual(again["changes"], [])
        op2 = engine.apply(again["id"])
        self.assertEqual((op2["status"], op2["write_count"]), ("succeeded", 0))

    def test_policy_writes_are_gated_and_admitted_after_readback(self):
        engine, _ = make_engine()
        op = engine.apply(engine.plan("baseline")["id"])
        ids = [s["id"] for s in op["steps"]]
        policy = [i for i, s in enumerate(op["steps"]) if s["id"].startswith("l1/flows")]
        gate = ids.index("l1/admission/eth3")
        verify = ids.index("verify-policy")
        self.assertLess(gate, policy[0])
        self.assertGreater(verify, policy[-1])
        self.assertEqual(ids[verify + 1:].count("l1/admission/eth3"), 1)

    def test_invalid_intent_zero_writes(self):
        engine, driver = make_engine()
        with self.assertRaises(Rejected) as ctx:
            engine.plan("invalid-example")
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("invalid_intent", 422))
        self.assertEqual(driver.writes, [])

    def test_unknown_intent_name_rejected(self):
        engine, _ = make_engine()
        with self.assertRaises(Rejected) as ctx:
            engine.plan("../../etc/passwd")
        self.assertEqual(ctx.exception.code, "unknown_intent")

    def test_physical_change_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "moved.yaml"
            path.write_text(BASELINE.read_text().replace("port: eth3, ipv4: 10.3.1.20,", "port: eth3, ipv4: 10.3.1.21,", 1))
            engine, driver = make_engine({"moved": path})
            with self.assertRaises(Rejected) as ctx:
                engine.plan("moved")
            self.assertEqual(ctx.exception.code, "needs_physical_change")
            self.assertEqual(driver.writes, [])

    def test_drift_detected_and_repaired(self):
        engine, driver = make_engine()
        engine.apply(engine.plan("baseline")["id"])
        driver.dev["s1"]["ospf"]["interface eth1"].append("ip ospf cost 50")
        plan = engine.plan("baseline")
        self.assertTrue(plan["drift"])
        self.assertEqual([c["id"] for c in plan["changes"]], ["s1/ospf/interface eth1"])
        self.assertEqual(engine.apply(plan["id"])["status"], "succeeded")
        self.assertEqual(engine.plan("baseline")["changes"], [])

    def test_extra_owned_objects_are_removed(self):
        engine, driver = make_engine()
        engine.apply(engine.plan("baseline")["id"])
        driver.dev["l3"]["vxlan"]["vx999"] = {"vni": 999, "local": "x", "remote": "y",
                                              "dstport": 4789, "learning": True}
        plan = engine.plan("baseline")
        self.assertEqual([(c["id"], c["action"]) for c in plan["changes"]],
                         [("l3/vxlan/vx999", "remove")])

    def test_stale_device_state_refused_with_zero_writes(self):
        engine, driver = make_engine()
        engine.apply(engine.plan("baseline")["id"])
        driver.dev["s1"]["ospf"]["interface eth1"].append("ip ospf cost 50")
        plan = engine.plan("baseline")
        driver.dev["l2"]["iface"]["vx100"]["mtu"] = 1400
        before = len(driver.writes)
        with self.assertRaises(Rejected) as ctx:
            engine.apply(plan["id"])
        self.assertEqual(ctx.exception.code, "stale_plan")
        self.assertEqual(len(driver.writes), before)

    def test_stale_intent_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "copy.yaml"
            path.write_text(BASELINE.read_text())
            engine, driver = make_engine({"copy": path})
            plan = engine.plan("copy")
            path.write_text(BASELINE.read_text().replace("dst_port: 8080, description: a1-to-a2-service}",
                                                         "dst_port: 8443, description: a1-to-a2-service}"))
            with self.assertRaises(Rejected) as ctx:
                engine.apply(plan["id"])
            self.assertEqual(ctx.exception.code, "stale_intent")
            self.assertEqual(driver.writes, [])

    def test_single_use_and_lock(self):
        engine, _ = make_engine()
        plan = engine.plan("baseline")
        with engine.lock:
            with self.assertRaises(Rejected) as ctx:
                engine.apply(plan["id"])
            self.assertEqual(ctx.exception.code, "writer_busy")
        engine.apply(plan["id"])
        with self.assertRaises(Rejected) as ctx:
            engine.apply(plan["id"])
        self.assertEqual(ctx.exception.code, "plan_already_used")

    def test_failure_rolls_back_and_verifies(self):
        engine, driver = make_engine()
        engine.apply(engine.plan("baseline")["id"])
        driver.dev["l1"]["flows"]["br-policy"] = {x for x in driver.dev["l1"]["flows"]["br-policy"]
                                                 if "0xc300000a0000" not in x}
        plan = engine.plan("baseline")
        driver.inject("admission:2")
        op = engine.apply(plan["id"])
        self.assertEqual(op["status"], "failed_rolled_back")
        self.assertTrue(op["rollback"]["verified"])
        self.assertEqual(engine.state()["observed_fingerprint"], plan["observed_fingerprint"])

    def test_failed_fresh_build_returns_to_empty(self):
        engine, driver = make_engine()
        plan = engine.plan("baseline")
        driver.inject("vxlan:3")
        op = engine.apply(plan["id"])
        self.assertEqual(op["status"], "failed_rolled_back")
        self.assertEqual(engine.state()["observed_fingerprint"], plan["observed_fingerprint"])

    def test_history_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            engine, driver = make_engine()
            engine.store = Path(d)
            for kind in ("plans", "operations"):
                (engine.store / kind).mkdir()
            op = engine.apply(engine.plan("baseline")["id"])
            unused = engine.plan("baseline")
            restarted = Engine(driver, engine.catalog, engine.layout, store=d)
            self.assertEqual(restarted.operation(op["id"])["status"], "succeeded")
            self.assertEqual(restarted.load("plans", op["plan_id"])["status"], "applied")
            self.assertEqual(restarted.load("plans", unused["id"])["status"], "expired")
            with self.assertRaises(Rejected) as ctx:
                restarted.apply(unused["id"])
            self.assertEqual(ctx.exception.code, "plan_expired")
            self.assertIsNone(restarted.load("plans", "../../etc/passwd"))

    def test_concurrent_apply_is_refused(self):
        engine, driver = make_engine()
        first, second = engine.plan("baseline"), engine.plan("baseline")
        driver.slow_down(1)
        result = {}
        thread = threading.Thread(target=lambda: result.update(op=engine.apply(first["id"])))
        thread.start()
        while not engine.lock.locked():
            pass
        with self.assertRaises(Rejected) as ctx:
            engine.apply(second["id"])
        self.assertEqual(ctx.exception.code, "writer_busy")
        thread.join()
        self.assertEqual(result["op"]["status"], "succeeded")
        with self.assertRaises(Rejected) as ctx:
            engine.apply(second["id"])
        self.assertEqual(ctx.exception.code, "stale_plan")

    def test_c5_limits(self):
        with tempfile.TemporaryDirectory() as d:
            modes = Path(d) / "modes.json"
            modes.write_text('{"maintenance": false, "experiment": true}')
            engine, driver = make_engine(modes=modes)
            engine.apply(engine.plan("baseline")["id"])
            flows = driver.dev["l1"]["flows"]["br-policy"]
            driver.dev["l1"]["flows"]["br-policy"] = {x for x in flows if "0xc300000a0000" not in x}
            plan = engine.plan("baseline")
            with self.assertRaises(Rejected) as ctx:
                engine.apply(plan["id"], origin="c5")
            self.assertEqual(ctx.exception.code, "recovery_blocked")
            modes.write_text('{"maintenance": false, "experiment": false}')
            driver.dev["s2"]["ospf"]["interface eth1"].append("ip ospf cost 40")
            wide = engine.plan("baseline")
            with self.assertRaises(Rejected) as ctx:
                engine.apply(wide["id"], origin="c5")
            self.assertEqual(ctx.exception.code, "recovery_scope")
            driver.dev["s2"]["ospf"]["interface eth1"].remove("ip ospf cost 40")
            plan = engine.plan("baseline")
            self.assertEqual([c["id"] for c in plan["changes"]], ["l1/flows/br-policy"])
            self.assertEqual(engine.apply(plan["id"], origin="c5")["status"], "succeeded")

    def test_intent_change_touches_policy_only_and_reverts(self):
        engine, _ = make_engine()
        engine.apply(engine.plan("baseline")["id"])
        original = engine.state()["observed_fingerprint"]
        plan = engine.plan("no-ipv6-service")
        self.assertEqual([c["id"] for c in plan["changes"]], ["l1/flows/br-policy"])
        engine.apply(plan["id"])
        engine.apply(engine.plan("baseline")["id"])
        self.assertEqual(engine.state()["observed_fingerprint"], original)


@unittest.skipUnless(shutil.which("yanglint"), "C1 validation needs yanglint")
class ServiceTests(unittest.TestCase):
    def setUp(self):
        from automation.c4.service import Audit, ChangeServer
        from security.service import TokenAuth
        self.dir = tempfile.TemporaryDirectory()
        self.token = secrets.token_urlsafe(32)
        self.engine, self.driver = make_engine()
        self.server = ChangeServer("127.0.0.1", 0, TokenAuth(self.token), self.engine,
                                   Audit(Path(self.dir.name) / "audit.jsonl"))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.dir.cleanup()

    def call(self, method, path, body=None, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        headers = {"Content-Type": "application/json"}
        if token is not False:
            headers["Authorization"] = "Bearer " + (token or self.token)
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = conn.getresponse()
        data = json.loads(r.read() or b"{}")
        conn.close()
        return r.status, data

    def test_requires_token(self):
        self.assertEqual(self.call("GET", "/state", token=False)[0], 401)
        self.assertEqual(self.call("GET", "/state", token="y" * 43)[0], 401)

    def test_plan_apply_operation_roundtrip(self):
        status, plan = self.call("POST", "/plan", {"intent": "baseline"})
        self.assertEqual(status, 200)
        status, op = self.call("POST", "/apply", {"plan_id": plan["id"]})
        self.assertEqual((status, op["status"]), (200, "succeeded"))
        status, again = self.call("GET", f"/operations/{op['id']}")
        self.assertEqual((status, again["id"]), (200, op["id"]))
        self.assertTrue(self.call("GET", "/state")[1]["in_sync"])

    def test_rejects_paths_and_bad_bodies(self):
        self.assertEqual(self.call("POST", "/plan", {"intent": "baseline", "path": "/x"})[0], 404)
        self.assertEqual(self.call("POST", "/plan", {"intent": "/etc/passwd"})[0], 400)
        self.assertEqual(self.call("POST", "/apply", {"plan_id": "../x"})[0], 400)
        self.assertEqual(self.call("GET", "/operations/op-000000000000")[0], 404)
        status, body = self.call("POST", "/plan", {"intent": "invalid-example"})
        self.assertEqual((status, body["error"]), (422, "invalid_intent"))
        self.assertEqual(self.driver.writes, [])

    def test_refuses_non_loopback(self):
        from automation.c4.service import ChangeServer
        from security.service import TokenAuth
        with self.assertRaises(ValueError):
            ChangeServer("0.0.0.0", 0, TokenAuth(self.token), self.engine, None)


if __name__ == "__main__":
    unittest.main()
