"""Start and stop one persistent C4-owned lab (INTEGRATION.md requirement 1)."""
import json
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import yaml

from automation.c4 import model
from automation.c4.driver import LabDriver
from automation.c4.engine import Engine, Rejected, lab_fabric_check
from automation.c4.substrate import C4Lab
from comparison.experiment import endpoint_macs
from topology.model import compile_plan

ROOT = Path(__file__).resolve().parents[2]
CATALOG = {
    "baseline": ROOT / "intent/teras-hub.yaml",
    "invalid-example": ROOT / "intent/examples/bad-tenant-in-management.yaml",
    "no-ipv6-service": ROOT / "automation/c4/intents/no-ipv6-service.yaml",
}
MODES = ROOT / "recovery/config/modes.json"


class Runtime:
    """The substrate (nodes, cables, endpoints, daemons) plus the C4 engine that configures it."""

    def __init__(self, catalog=None, fail_kind=None, modes_file=MODES, store=None):
        self.catalog = dict(CATALOG, **(catalog or {}))
        self.lab = self.engine = None
        self.fail_kind, self.modes_file, self.store = fail_kind, modes_file, store

    def start(self):
        # The substrate layout comes from the *validated* baseline intent.
        intent = yaml.safe_load(Path(self.catalog["baseline"]).read_text())
        c2 = compile_plan(intent)
        layout = model.physical_layout(c2)
        Engine(None, self.catalog, layout).check_intent("baseline")  # C1 check before any write
        self.lab = C4Lab(c2)
        self.lab_generation = uuid4().hex
        self.lab.start_substrate(endpoint_macs(intent))
        driver = LabDriver(self.lab, fail_kind=self.fail_kind)
        self.engine = Engine(driver, self.catalog, layout, fabric_check=lab_fabric_check(self.lab),
                             modes_file=self.modes_file, store=self.store, lab_generation=self.lab_generation)
        return self

    def build(self, name="baseline"):
        plan = self.engine.plan(name)
        op = self.engine.apply(plan["id"])
        if op["status"] != "succeeded":
            raise RuntimeError(f"build failed: {op['status']}: {op['steps'][-1]}")
        return plan, op

    def close(self, keep=None):
        if self.lab is None:
            return
        try:
            self.lab.close()
        finally:
            if keep:
                logs = Path(keep)
                for path in self.lab.temp.rglob("*.log"):
                    dest = logs / path.relative_to(self.lab.temp)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)
            shutil.rmtree(self.lab.temp, ignore_errors=True)


def versions():
    try:
        return subprocess.check_output(["dpkg-query", "-W", "openvswitch-switch", "frr", "mininet",
                                        "iproute2", "libyang2-tools"], text=True)
    except (OSError, subprocess.CalledProcessError):
        return "unavailable\n"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str) + "\n")


__all__ = ["Runtime", "Rejected", "CATALOG", "versions", "save"]
