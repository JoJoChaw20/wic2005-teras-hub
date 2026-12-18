"""C4 change engine (ADR-004): check -> plan -> apply -> verify.

* ``plan`` is read-only: it validates the intent with C1, reads the devices and
  records two fingerprints (intent and observed configuration) and an ordered delta.
* ``apply`` takes a plan ID under a single-writer lock, re-checks both
  fingerprints, refuses stale plans with zero writes, writes in ADR order, verifies
  by reading back, and rolls back (then re-verifies) if anything fails.
"""
import json
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path

import yaml

from automation.c4 import model
from automation.c4.auth import OPERATOR, RECOVERY
from automation.validate import fingerprint, validate
from comparison.policy import check_supported
from topology.model import compile_plan
from topology.routing import expected_fabric, read_fabric


class Rejected(Exception):
    """A request refused before any device write. ``code`` is a fixed reason."""

    def __init__(self, code, detail="", status=409):
        super().__init__(detail or code)
        self.code, self.detail, self.status = code, detail, status


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Engine:
    def __init__(self, driver, catalog, layout, fabric_check=None, modes_file=None,
                 apply_timeout=180, settle=10, store=None):
        self.driver = driver
        self.catalog = dict(catalog)          # intent name -> path, fixed at startup
        self.layout = layout                  # physical layout C4 cannot change
        self.fabric_check = fabric_check      # callable(plan) -> None, raises on mismatch
        self.modes_file = Path(modes_file) if modes_file else None
        self.apply_timeout = apply_timeout
        self.settle = settle                  # seconds to wait for readback to converge
        self.lock = threading.Lock()
        self.plans, self.operations = {}, {}
        # History on disk: every plan and operation as JSON, kept across restarts.
        self.store = Path(store) if store else None
        if self.store:
            for kind in ("plans", "operations"):
                (self.store / kind).mkdir(parents=True, exist_ok=True)
        self.active_intent = None

    # ----------------------------------------------------------------- intent
    def check_intent(self, name):
        """C1 validation of a private snapshot; returns (intent, fingerprint, c2 plan)."""
        if name not in self.catalog:
            raise Rejected("unknown_intent", status=400)
        data = Path(self.catalog[name]).read_bytes()
        with tempfile.TemporaryDirectory(prefix="teras-c4-") as directory:
            snapshot = Path(directory) / "intent.yaml"
            snapshot.write_bytes(data)
            ok, message, digest = validate(snapshot)
        if not ok:
            raise Rejected("invalid_intent", str(message)[-2000:], status=422)
        intent = yaml.safe_load(data)
        if fingerprint(intent) != digest:
            raise Rejected("intent_changed_during_check", status=409)
        try:
            check_supported(intent)
            c2 = compile_plan(intent)
        except (ValueError, KeyError, AssertionError) as error:
            raise Rejected("unsupported_intent", str(error)[:500], status=422) from None
        if model.physical_layout(c2) != self.layout:
            raise Rejected("needs_physical_change", "intent changes nodes, cabling or "
                           "endpoint addressing; rebuild the lab instead", status=422)
        return intent, digest, c2

    def desired(self, intent, c2):
        hosts = sorted({"a1", "a2"} & {a["id"] for a in c2["attachments"]})
        return model.build(intent, c2, self.driver.identities(hosts))

    # ---------------------------------------------------------------- observe
    def observe(self, desired):
        d = self.driver
        devices = sorted({spec["device"] for spec in desired.resources.values()})
        observed = {}
        cache = {}
        for device in devices:
            cache[device] = dict(ospf=d.ospf_get(device), bridges=d.bridges_get(device),
                                 ports=d.ports_get(device), vxlan=d.vxlan_get(device))
        for r, spec in desired.resources.items():
            kind, device, name = spec["kind"], spec["device"], spec["name"]
            c = cache[device]
            if kind == "sysctl":
                observed[r] = d.sysctl_get(device, name)
            elif kind == "iface":
                observed[r] = d.iface_get(device, name)
            elif kind == "admission":
                iface = d.iface_get(device, name)
                observed[r] = None if iface is None else {"up": iface["up"]}
            elif kind == "ospf":
                observed[r] = c["ospf"].get(name)
            elif kind == "ovs-bridge":
                observed[r] = c["bridges"].get(name)
            elif kind == "ovs-port":
                observed[r] = c["ports"].get(name)
            elif kind == "vxlan":
                observed[r] = c["vxlan"].get(name)
            elif kind == "veth":
                observed[r] = d.veth_get(device, name)
            elif kind == "flows":
                observed[r] = d.flows_get(device, name, desired.entries)
        # Extras of kinds C4 owns: reported in the plan, removed on apply.
        for device, c in cache.items():
            for kind, items in (("ospf", c["ospf"]), ("ovs-bridge", c["bridges"]),
                                ("ovs-port", c["ports"]), ("vxlan", c["vxlan"])):
                for name, value in items.items():
                    observed.setdefault(model.rid(device, kind, name), value)
        return observed

    @staticmethod
    def observed_fingerprint(observed):
        # Readback only: counters, durations, learned MACs and process paths are
        # never collected, so the hash changes only when managed config changes.
        return model.sha256({k: v for k, v in sorted(observed.items()) if v is not None})

    # ------------------------------------------------------------------- plan
    def plan(self, name):
        writes_before = len(self.driver.writes)
        intent, digest, c2 = self.check_intent(name)
        desired = self.desired(intent, c2)
        observed = self.observe(desired)
        changes = model.delta(desired, observed)
        plan = dict(id="plan-" + uuid.uuid4().hex[:12], created=now(), intent=name,
                    principal=OPERATOR,
                    intent_fingerprint=digest,
                    observed_fingerprint=self.observed_fingerprint(observed),
                    status="planned", changes=changes, summary=self._summary(changes),
                    drift=bool(changes) and self.active_intent == (name, digest))
        if len(self.driver.writes) != writes_before:
            raise AssertionError("plan performed a write")  # defensive: must never happen
        plan["writes"] = 0
        self.plans[plan["id"]] = dict(plan=plan, desired=desired, observed=observed, c2=c2)
        self._save("plans", plan)
        return plan

    @staticmethod
    def _summary(changes):
        out = {}
        for c in changes:
            key = f"{model.PHASES[c['phase']]}:{c['action']}"
            out[key] = out.get(key, 0) + 1
        return out

    # ------------------------------------------------------------------ state
    def state(self, name="baseline"):
        intent, digest, c2 = self.check_intent(name)
        desired = self.desired(intent, c2)
        observed = self.observe(desired)
        changes = model.delta(desired, observed)
        return dict(intent=name, intent_fingerprint=digest,
                    observed_fingerprint=self.observed_fingerprint(observed),
                    in_sync=not changes, pending_changes=len(changes),
                    active_intent=self.active_intent and self.active_intent[0],
                    test_fault=self.driver.fail_kind,
                    managed={k: v for k, v in sorted(observed.items())})

    # ------------------------------------------------------------------ apply
    def _modes_block(self):
        if not self.modes_file or not self.modes_file.exists():
            return None
        modes = json.loads(self.modes_file.read_text())
        for flag in ("maintenance", "experiment"):
            if modes.get(flag) is True:
                return flag
        return None

    def apply(self, plan_id, origin=OPERATOR, *, principal=None):
        if (origin not in (OPERATOR, RECOVERY)
                or (principal is not None and (principal != OPERATOR or origin != principal))):
            raise Rejected("authorization_failed", status=403)
        if not self.lock.acquire(blocking=False):
            raise Rejected("writer_busy", "another apply holds the single-writer lock")
        try:
            if principal is not None and self.load_for("plans", plan_id, principal) is None:
                raise Rejected("unknown_plan", status=404)
            plan = self.plans.get(plan_id, {}).get("plan")
            status = plan["status"] if plan is not None else None
            try:
                op = self._apply_locked(plan_id, origin)
                self._save("operations", op)
                return op
            finally:
                if plan is not None and plan["status"] != status:
                    self._save("plans", plan)
        finally:
            self.lock.release()

    def _apply_locked(self, plan_id, origin):
        record = self.plans.get(plan_id)
        if record is None:
            if self.load("plans", plan_id):
                # Recorded by an earlier service run: that lab no longer exists.
                raise Rejected("plan_expired", "plan belongs to an earlier service run")
            raise Rejected("unknown_plan", status=404)
        plan = record["plan"]
        if plan["status"] != "planned":
            raise Rejected("plan_already_used", f"plan status is {plan['status']}")
        if origin == RECOVERY:
            blocked = self._modes_block()
            if blocked:
                raise Rejected("recovery_blocked", f"{blocked} mode is on")
            # ADR-005: C5 may only re-add the approved missing rule 10 of the baseline.
            flows = [c for c in plan["changes"] if c["kind"] == "flows"]
            if (plan["intent"] != "baseline" or len(flows) != 1 or len(plan["changes"]) != 1
                    or flows[0]["before"]["extra"]
                    or not all("cookie=0xc300000a" in x for x in flows[0]["before"]["missing"])):
                raise Rejected("recovery_scope", "C5 may only re-add missing baseline rule 10")
        writes_before = len(self.driver.writes)
        # Re-check both fingerprints under the lock. Stale -> refuse, zero writes.
        try:
            intent, digest, c2 = self.check_intent(plan["intent"])
        except Rejected as error:
            plan["status"] = "rejected"
            raise Rejected("stale_intent", f"intent no longer valid: {error.code}") from None
        if digest != plan["intent_fingerprint"]:
            plan["status"] = "rejected"
            raise Rejected("stale_intent", "intent file changed since plan")
        desired = self.desired(intent, c2)
        observed = self.observe(desired)
        if self.observed_fingerprint(observed) != plan["observed_fingerprint"]:
            plan["status"] = "rejected"
            raise Rejected("stale_plan", "device configuration changed since plan")
        assert len(self.driver.writes) == writes_before
        plan["status"] = "applying"
        op = dict(id="op-" + uuid.uuid4().hex[:12], plan_id=plan_id, origin=origin, principal=origin,
                  intent=plan["intent"], intent_fingerprint=digest, started=now(),
                  status="running", steps=[], verification=None, rollback=None)
        self.operations[op["id"]] = op
        deadline = time.monotonic() + self.apply_timeout
        done = []
        try:
            for step in self._steps(plan["changes"], desired, observed):
                if time.monotonic() > deadline:
                    raise TimeoutError("apply deadline exceeded")
                if step.get("verify_policy"):
                    self._verify_phase(desired, 3)
                    op["steps"].append(dict(id="verify-policy", result="ok", at=now()))
                    continue
                self._execute(step, desired)
                done.append(step)
                op["steps"].append(dict(id=step["id"], action=step["action"],
                                        reason=step.get("reason"), result="ok", at=now()))
            op["verification"] = self._verify(desired, c2)
            op["status"] = "succeeded"
            plan["status"] = "applied"
            self.active_intent = (plan["intent"], digest)
        except Exception as error:  # noqa: BLE001 - every failure is reported and rolled back
            op["steps"].append(dict(id="failure", result="error", error=str(error)[:500], at=now()))
            op["status"] = "failed"
            plan["status"] = "failed"
            op["rollback"] = self._rollback(done, desired, plan["observed_fingerprint"])
            op["status"] = ("failed_rolled_back" if op["rollback"]["verified"]
                            else "failed_rollback_incomplete")
        op["writes"] = self.driver.writes[writes_before:]
        op["write_count"] = len(op["writes"])
        op["finished"] = now()
        return op

    def _steps(self, changes, desired, observed):
        """Insert A1 gating around policy writes: admit only after policy readback."""
        steps = list(changes)
        policy = [i for i, c in enumerate(steps) if c["phase"] == 3]
        if not policy or not desired.stage_leaf:
            return steps
        port = next(spec["name"] for spec in desired.resources.values()
                    if spec["kind"] == "admission" and spec["device"] == desired.stage_leaf
                    and model.rid(spec["device"], "ovs-port", spec["name"]) in desired.resources
                    and desired.resources[model.rid(spec["device"], "ovs-port", spec["name"])]
                    ["value"]["bridge"] == model.POLICY_BRIDGE)
        admit_id = model.rid(desired.stage_leaf, "admission", port)
        gate = dict(id=admit_id, action="gate", phase=3, kind="admission",
                    device=desired.stage_leaf, name=port, before=observed.get(admit_id),
                    after={"up": False},
                    reason="close A1 admission before policy writes")
        last = policy[-1]
        after = [dict(verify_policy=True)]
        if not any(c["id"] == admit_id for c in steps):
            after.append(dict(id=admit_id, action="admit", phase=4, kind="admission",
                              device=desired.stage_leaf, name=port, before={"up": False},
                              after=desired.resources[admit_id]["value"],
                              reason="re-admit A1 after verified policy"))
        return steps[:policy[0]] + [gate] + steps[policy[0]:last + 1] + after + steps[last + 1:]

    def _execute(self, step, desired, rollback=False):
        d, kind, device, name = self.driver, step["kind"], step["device"], step["name"]
        target = step["before"] if rollback else step["after"]
        current = step["after"] if rollback else step["before"]
        if kind == "flows":
            if rollback:
                d.flows_restore(device, name, (step["before"] or {}).get("table", []))
            else:
                d.flows_set(device, name, desired.entries)
            return
        setter = {"sysctl": d.sysctl_set, "iface": d.iface_set, "admission": d.admission_set,
                  "ospf": d.ospf_set, "ovs-bridge": d.bridge_set, "ovs-port": d.port_set,
                  "vxlan": d.vxlan_set, "veth": d.veth_set}[kind]
        setter(device, name, target, current)

    def _settled(self, desired, settle, removals=True):
        """Read back until it matches (daemons apply some settings asynchronously)."""
        deadline = time.monotonic() + settle
        while True:
            observed = self.observe(desired)
            pending = [c for c in model.delta(desired, observed)
                       if removals or c["action"] != "remove"]
            if not pending or time.monotonic() >= deadline:
                return observed, pending
            time.sleep(0.5)

    def _verify_phase(self, desired, phase):
        sub = model.Desired({r: s for r, s in desired.resources.items() if s["phase"] == phase},
                            desired.entries, desired.stage_leaf)
        _, pending = self._settled(sub, self.settle, removals=False)
        if pending:
            raise RuntimeError(f"phase {model.PHASES[phase]} readback mismatch: "
                               f"{[c['id'] for c in pending][:10]}")

    def _verify(self, desired, c2):
        observed, remaining = self._settled(desired, self.settle)
        if remaining:
            raise RuntimeError(f"readback mismatch after apply: {[c['id'] for c in remaining][:10]}")
        result = dict(readback="in_sync", observed_fingerprint=self.observed_fingerprint(observed))
        if self.fabric_check:
            self.fabric_check(c2)
            result["fabric"] = "ospf_full_and_ecmp_routes_match"
        return result

    def _rollback(self, done, desired, original_fingerprint):
        errors = []
        for step in reversed(done):
            try:
                self._execute(step, desired, rollback=True)
            except Exception as error:  # noqa: BLE001
                errors.append(dict(id=step["id"], error=str(error)[:300]))
        deadline = time.monotonic() + self.settle
        while True:
            after = self.observed_fingerprint(self.observe(desired))
            if after == original_fingerprint or time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        return dict(undone=len(done), errors=errors, observed_fingerprint=after,
                    verified=not errors and after == original_fingerprint)

    def _save(self, kind, record):
        if not self.store:
            return
        path = self.store / kind / f"{record['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=1, default=str) + "\n")
        tmp.replace(path)  # atomic: a reader never sees half a file

    def load(self, kind, record_id):
        """A plan or operation from memory, else from the on-disk history."""
        prefix = {"plans": "plan", "operations": "op"}.get(kind)
        if prefix is None or not re.fullmatch(rf"{prefix}-[0-9a-f]{{12}}", record_id):
            return None
        live = self.plans.get(record_id, {}).get("plan") if kind == "plans" else \
            self.operations.get(record_id)
        if live is not None:
            return live
        if self.store:
            path = self.store / kind / f"{record_id}.json"
            if path.exists():
                record = json.loads(path.read_text())
                if kind == "plans" and record.get("status") == "planned":
                    record["status"] = "expired"
                return record
        return None

    def load_for(self, kind, record_id, principal):
        if principal != OPERATOR:
            return None
        record = self.load(kind, record_id)
        # Pre-2A history is operator-readable; its plans still expire on restart.
        if record is not None and record.get("principal", OPERATOR) == principal:
            return record
        return None

    def operation(self, op_id):
        record = self.load("operations", op_id)
        if record is None:
            raise Rejected("unknown_operation", status=404)
        return record


def lab_fabric_check(lab, timeout=60):
    def check(c2):
        deadline = time.monotonic() + timeout
        expected = expected_fabric(c2)
        while True:
            if read_fabric(lab) == expected:
                return
            if time.monotonic() > deadline:
                raise RuntimeError("OSPF neighbours or ECMP routes differ from the intent")
            time.sleep(0.5)
    return check
