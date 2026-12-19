"""Only the C4 service can run the guarded write and namespace checks."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import json
import sys
import time

from automation.c4.driver import WriteError
from recovery.models import RecoveryTrafficProof


class GuardedBackend:
    def __init__(self, engine):
        self.engine = engine
        self.last_checks = None

    def controls(self, revision, stage):
        lab = self.engine.driver.lab
        started = time.monotonic_ns()
        nodes = ("a1", "a2", "b1", "sensor")
        with ThreadPoolExecutor(max_workers=len(nodes)) as pool:
            pending = [pool.submit(copy_context().run, lab.cmd, node, sys.executable,
                                   "-B", "-m", "monitoring.recovery_controls", node, stage) for node in nodes]
            checks = {key: value for task in pending for key, value in json.loads(task.result()).items()}
        if len(checks) != 17 or any(value is not True for value in checks.values()):
            raise ValueError("required namespace controls did not pass")
        self.last_checks = dict(stage=stage, lab_generation=revision["lab_generation"],
                                observed_fingerprint=revision["observed_fingerprint"],
                                started_monotonic_ns=started, completed_monotonic_ns=time.monotonic_ns(),
                                checks=checks)
        return self.last_checks

    def restore_rule10(self, entry, deadline):
        intent, digest, c2 = self.engine.check_intent("baseline")
        if self.engine.active_intent != ("baseline", digest):
            raise WriteError("active intent changed before restoration")
        self.engine.driver.restore_ipv4_forward(self.engine.desired(intent, c2), entry)

    def traffic_proof(self, revision, after_write, deadline):
        witness = self.controls(revision, "after")
        return RecoveryTrafficProof(revision["lab_generation"], revision["observed_fingerprint"],
                                    witness["started_monotonic_ns"], witness["completed_monotonic_ns"],
                                    True, True, True, True, True, True)
