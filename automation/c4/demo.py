"""Every ADR-004 safety claim, exercised through the real HTTP API on a live lab.

Hand changes are made directly on the devices (as a person at the console would)
to create drift, stale plans and the C5 rule-10 case. The one injected write
failure is a declared test hook and is labelled as such in the evidence.
"""
import http.client
import json
import threading
import time

from automation.c4.runtime import Runtime, save
from automation.c4.service import Audit, ChangeServer
from security.service import TokenAuth

RULE10 = "cookie=0xc300000a0000/0xffffffffffffffff"


class Client:
    def __init__(self, port, token):
        self.port, self.token = port, token

    def call(self, method, path, body=None, token=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + (self.token if token is True else token)
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        data = json.loads(response.read() or b"{}")
        conn.close()
        return response.status, data


class Recorder:
    def __init__(self, out):
        self.out, self.steps = out, []

    def check(self, name, claim, passed, **facts):
        self.steps.append(dict(step=len(self.steps) + 1, name=name, claim=claim,
                               passed=bool(passed), **facts))
        print(f"{'PASS' if passed else 'FAIL'} {len(self.steps):02} {name}: {claim}", flush=True)
        save(self.out / "demo.json", self.steps)
        if not passed:
            raise AssertionError(f"{name}: {claim} -> {facts}")


def run(out, token, skip_traffic=False, traffic=None):
    runtime = Runtime(modes_file=out / "modes.json", store=out / "store")
    rec = Recorder(out)
    server = None
    try:
        runtime.start()
        engine, lab, driver = runtime.engine, runtime.lab, runtime.engine.driver
        audit = Audit(out / "audit.jsonl")
        server = ChangeServer("127.0.0.1", 0, TokenAuth(token), engine, audit)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        api = Client(server.server_port, token)
        writes = lambda: len(driver.writes)  # noqa: E731
        ofctl = ["ovs-ofctl", "-O", "OpenFlow13", "del-flows", f"unix:{lab.temp}/l1/br-policy.mgmt"]

        def fp():
            return api.call("GET", "/state")[1]["observed_fingerprint"]

        # 1. Authentication (ADR-006): no token / wrong token -> 401.
        s1, _ = api.call("GET", "/state", token=False)
        s2, _ = api.call("GET", "/state", token="x" * 43)
        rec.check("auth", "requests without the right bearer token get 401", s1 == s2 == 401,
                  no_token=s1, wrong_token=s2)

        # 2. Invalid intent: rejected by C1 with zero device writes.
        before, w = fp(), writes()
        status, body = api.call("POST", "/plan", {"intent": "invalid-example"})
        rec.check("invalid-intent", "invalid intent -> 422, zero writes, devices unchanged",
                  status == 422 and body["error"] == "invalid_intent" and writes() == w
                  and fp() == before, status=status, error=body.get("error"), writes=writes() - w)
        save(out / "steps/02-invalid-intent.json", body)

        # 3. Build the whole network from the intent through plan/apply.
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        save(out / "steps/03-plan-build.json", plan)
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"]})
        save(out / "steps/03-apply-build.json", op)
        status2, op2 = api.call("GET", f"/operations/{op['id']}")
        rec.check("build", "fresh lab built from intent; readback in sync; OSPF/ECMP verified",
                  status == 200 and op["status"] == "succeeded" and status2 == 200
                  and op2["verification"]["readback"] == "in_sync",
                  planned=len(plan["changes"]), summary=plan["summary"], writes=op["write_count"],
                  operation=op["id"])
        built_fp, build_op = fp(), op["id"]

        if not skip_traffic:
            result = traffic(runtime, out / "traffic-baseline")
            rec.check("traffic", "same-tenant reachability, identity, 1450 MTU, C3 packet matrix",
                      True, **result)

        # 4. Idempotence: an unchanged intent gives an empty plan and a zero-write apply.
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"]})
        rec.check("idempotent", "second plan is empty and its apply makes zero writes",
                  not plan["changes"] and op["status"] == "succeeded" and op["write_count"] == 0,
                  changes=len(plan["changes"]), writes=op["write_count"])

        # 5. Drift: two hand changes are found and nothing else.
        lab.cmd("l1", *ofctl, RULE10)
        lab.vty("s1", "-c", "configure terminal", "-c", "interface eth1", "-c", "ip ospf cost 50")
        status, drift = api.call("POST", "/plan", {"intent": "baseline"})
        save(out / "steps/05-drift-plan.json", drift)
        ids = sorted(c["id"] for c in drift["changes"])
        rec.check("drift", "hand changes (rule 10 deleted, s1 OSPF cost) reported as drift",
                  drift["drift"] and ids == ["l1/flows/br-policy", "s1/ospf/interface eth1"],
                  changes=ids)

        # 6. Stale plan: one more hand change after planning -> refused, zero writes.
        lab.cmd("l2", "ip", "link", "set", "vx100", "mtu", "1400")
        w = writes()
        status, body = api.call("POST", "/apply", {"plan_id": drift["id"]})
        rec.check("stale-plan", "device changed after plan -> 409 stale_plan, zero writes",
                  status == 409 and body["error"] == "stale_plan" and writes() == w,
                  status=status, error=body.get("error"), writes=writes() - w)

        # 7. Repair through a fresh plan, then prove convergence and single use.
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"]})
        save(out / "steps/07-apply-repair.json", op)
        again = api.call("POST", "/plan", {"intent": "baseline"})[1]
        reuse = api.call("POST", "/apply", {"plan_id": plan["id"]})
        rec.check("repair", "3 drifted objects repaired; next plan empty; plan IDs single-use",
                  op["status"] == "succeeded" and len(plan["changes"]) == 3 and not again["changes"]
                  and reuse[0] == 409 and reuse[1]["error"] == "plan_already_used"
                  and fp() == built_fp,
                  changes=[c["id"] for c in plan["changes"]], writes=op["write_count"],
                  steps=[s["id"] for s in op["steps"]])

        # 8. Single writer, two real applies: A is slowed (test hook) so it holds the lock
        #    while B arrives. B is refused; after A finishes, B's plan is stale.
        lab.cmd("l1", *ofctl, RULE10)
        plan_a = api.call("POST", "/plan", {"intent": "baseline"})[1]
        plan_b = api.call("POST", "/plan", {"intent": "baseline"})[1]
        result_a = {}
        driver.slow_down(3)
        first = threading.Thread(target=lambda: result_a.update(
            zip(("status", "op"), api.call("POST", "/apply", {"plan_id": plan_a["id"]}))))
        first.start()
        deadline = time.monotonic() + 30
        while not engine.lock.locked() and time.monotonic() < deadline:
            time.sleep(0.05)
        busy = api.call("POST", "/apply", {"plan_id": plan_b["id"]})
        first.join(120)
        later = api.call("POST", "/apply", {"plan_id": plan_b["id"]})
        rec.check("single-writer", "two concurrent applies: the second gets 409 writer_busy; "
                  "retried after the first finishes, its plan is stale (409)",
                  busy[0] == 409 and busy[1]["error"] == "writer_busy"
                  and result_a.get("op", {}).get("status") == "succeeded"
                  and later[0] == 409 and later[1]["error"] == "stale_plan" and fp() == built_fp,
                  second_apply=busy[1].get("error"), first_apply=result_a.get("op", {}).get("status"),
                  second_retry=later[1].get("error"),
                  note="the first apply's first write was delayed 3 s by a test hook")

        # 9. Partial failure: the re-admission write after the policy repair fails
        #    (declared test injection). Everything done so far is rolled back and verified.
        lab.cmd("l1", *ofctl, RULE10)
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        planned_fp = plan["observed_fingerprint"]
        driver.inject("admission:2")
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"]})
        save(out / "steps/09-apply-injected-failure.json", op)
        rec.check("partial-failure", "mid-apply failure -> rolled back, device state equals pre-apply",
                  status == 500 and op["status"] == "failed_rolled_back" and op["rollback"]["verified"]
                  and fp() == planned_fp,
                  injected="admission:2 (TEST HOOK)", undone=op["rollback"]["undone"],
                  writes=op["write_count"])

        # 10. C5 contract: recovery is refused in experiment mode and outside policy scope,
        #     and allowed for the rule-10 repair otherwise.
        save(out / "modes.json", {"maintenance": False, "experiment": True})
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        blocked = api.call("POST", "/apply", {"plan_id": plan["id"], "origin": "c5"})
        save(out / "modes.json", {"maintenance": False, "experiment": False})
        lab.vty("s2", "-c", "configure terminal", "-c", "interface eth1", "-c", "ip ospf cost 40")
        status, wide = api.call("POST", "/plan", {"intent": "baseline"})
        scope = api.call("POST", "/apply", {"plan_id": wide["id"], "origin": "c5"})
        lab.vty("s2", "-c", "configure terminal", "-c", "interface eth1", "-c", "ip ospf cost 10")
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"], "origin": "c5"})
        save(out / "steps/10-c5-rule10.json", op)
        rec.check("c5-recovery", "C5 blocked in experiment mode and for non-policy changes; "
                  "rule-10 repair allowed",
                  blocked[1].get("error") == "recovery_blocked" and scope[1].get("error") ==
                  "recovery_scope" and op["status"] == "succeeded"
                  and [c["id"] for c in plan["changes"]] == ["l1/flows/br-policy"]
                  and fp() == built_fp,
                  experiment_mode=blocked[1].get("error"), wider_plan=scope[1].get("error"),
                  repair_writes=op["write_count"])

        # Bundle atomicity on the switch itself: one rejected flow -> nothing applied.
        intent, _, c2 = engine.check_intent("baseline")
        desired = engine.desired(intent, c2)
        names = sorted({e.ingress for e in desired.entries} | {e.egress for e in desired.entries})
        lines = driver.render(desired.entries, driver.ofports("l1", names))
        bad = lab.temp / "c4-demo-bad.flows"
        bad.write_text("\n".join(lines + ["priority=5,in_port=1,actions=meter:77,output:2"]) + "\n")
        replace = ["ovs-ofctl", "-O", "OpenFlow13", "replace-flows",
                   f"unix:{lab.temp}/l1/br-policy.mgmt", bad]
        lab.cmd("l1", *ofctl, RULE10)
        before = fp()
        bundled = lab.cmd("l1", *replace[:3], "--bundle", *replace[3:], check=False)
        after_bundle = fp()
        lab.cmd("l1", *replace, check=False)
        after_plain = api.call("POST", "/plan", {"intent": "baseline"})[1]
        rec.check("bundle-atomic", "a batch with one switch-rejected flow: with --bundle nothing "
                  "changes; without it the good flows land (partial)",
                  "OFPBFC_MSG_FAILED" in bundled and after_bundle == before
                  and not after_plain["changes"],
                  bundle_error="OFPBFC_MSG_FAILED", unbundled_left_rule10_installed=True,
                  note="direct ovs-ofctl on L1; C4 itself always uses --bundle")
        status, op = api.call("POST", "/apply", {"plan_id": after_plain["id"]})

        # History survives a service restart: a new engine on the same store
        # serves earlier operations, and an unapplied old plan cannot be applied.
        unused = api.call("POST", "/plan", {"intent": "baseline"})[1]
        from automation.c4.engine import Engine, Rejected
        restarted = Engine(driver, runtime.catalog, engine.layout, store=out / "store")
        old_op = restarted.operation(build_op)
        old_plan = restarted.load("plans", unused["id"])
        try:
            restarted.apply(unused["id"])
            refused = None
        except Rejected as error:
            refused = error.code
        rec.check("history", "after a restart, saved operations are readable and old plans "
                  "are expired, not applicable",
                  old_op["status"] == "succeeded" and old_plan["status"] == "expired"
                  and refused == "plan_expired",
                  build_operation=old_op["id"], old_plan_status=old_plan["status"],
                  apply_old_plan=refused, files=len(list((out / "store").rglob("*.json"))))

        # 11. Intent change and verified revert: drop IPv6 rules 20/21, then reapply baseline.
        status, plan = api.call("POST", "/plan", {"intent": "no-ipv6-service"})
        save(out / "steps/11-plan-change.json", plan)
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"]})
        change = [c["id"] for c in plan["changes"]]
        flows = plan["changes"][0]["before"] if change == ["l1/flows/br-policy"] else {}

        def cookies(lines):
            return {line.split("cookie=")[1].split()[0].rstrip(",") for line in lines if "cookie=" in line}
        # C3 numbers priorities by rule position, so later rules are re-prioritised too;
        # only the cookies of rules 20 (0x14) and 21 (0x15) may disappear.
        gone = sorted(cookies(flows.get("extra", [])) - cookies(flows.get("missing", [])))
        facts = dict(changes=change, cookies_removed=gone, flows_deleted=len(flows.get("extra", [])),
                     flows_added=len(flows.get("missing", [])), writes=op["write_count"])
        if not skip_traffic:
            from comparison.probes import http, services
            hosts = {a["id"]: a for a in lab.plan["attachments"]}
            with services(lab):
                facts["ipv4_http"] = http(lab, "a1", hosts["a2"]["ipv4"]) == "a2"
                try:
                    http(lab, "a1", hosts["a2"]["ipv6"])
                    facts["ipv6_http_denied"] = False
                except RuntimeError:
                    facts["ipv6_http_denied"] = True
        rec.check("intent-change", "only rules 20/21 disappear from the policy; IPv6 service now denied",
                  op["status"] == "succeeded" and change == ["l1/flows/br-policy"] and gone
                  and all(c[:10] in ("0xc3000014", "0xc3000015") for c in gone)
                  and facts.get("ipv6_http_denied", True) and facts.get("ipv4_http", True), **facts)
        status, plan = api.call("POST", "/plan", {"intent": "baseline"})
        status, op = api.call("POST", "/apply", {"plan_id": plan["id"]})
        rec.check("revert", "reapplying baseline restores the exact original fingerprint",
                  op["status"] == "succeeded" and fp() == built_fp, writes=op["write_count"],
                  fingerprint=built_fp)
        if not skip_traffic:
            result = traffic(runtime, out / "traffic-after-revert")
            rec.check("traffic-after-revert", "full traffic checks pass again after revert", True,
                      **result)

        state = api.call("GET", "/state")[1]
        save(out / "steps/final-state.json", state)
        rec.check("final", "network in sync with baseline", state["in_sync"],
                  observed_fingerprint=state["observed_fingerprint"],
                  intent_fingerprint=state["intent_fingerprint"])
        print(f"PASS C4 demo: {len(rec.steps)} checks; evidence {out}", flush=True)
        return 0
    finally:
        if server:
            server.shutdown()
            server.server_close()
        runtime.close(keep=out / "daemon-logs")
