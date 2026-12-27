"""ADR-007 recurrence check: monitoring probes must match the validated C1 intent."""
import copy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from automation import service_inventory, validate

ROOT = Path(__file__).resolve().parents[1]
INTENT = yaml.safe_load((ROOT / "intent/teras-hub.yaml").read_text(encoding="utf-8"))


def host(intent, name):
    return next(a for a in intent["attachments"] if a["id"] == name)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.probes = service_inventory.monitored_probes()

    def problems(self, intent=None, probes=None):
        return service_inventory.check(intent or INTENT, probes or self.probes)

    def test_current_probes_match_intent(self):
        self.assertEqual(self.problems(), [])
        names = {(p["source"], p["destination"], p["tenant"]) for p in self.probes}
        self.assertEqual(names, {("a1", "a2", "startup"), ("b1", "b2", "research")})

    def test_research_tenant_is_monitored(self):
        # The ADR-007 cause: research had no probe at all.
        self.assertTrue(any(p["tenant"] == "research" and p["port"] == 8080 for p in self.probes))

    def test_moved_destination_address_is_caught(self):
        intent = copy.deepcopy(INTENT)
        host(intent, "b2")["ipv4"] = "10.3.1.21"
        self.assertTrue(any("b2-v4" in p and "10.3.1.21" in p for p in self.problems(intent)))

    def test_destination_in_other_tenant_is_caught(self):
        intent = copy.deepcopy(INTENT)
        host(intent, "b2")["tenant"] = "startup"
        self.assertTrue(any("destination b2" in p for p in self.problems(intent)))

    def test_wrong_tenant_label_is_caught(self):
        probes = copy.deepcopy(self.probes)
        for p in probes:
            if p["source"] == "b1":
                p["tenant"] = "startup"   # A2 success must never stand in for research
        self.assertTrue(self.problems(probes=probes))

    def test_wrong_expected_identity_is_caught(self):
        probes = copy.deepcopy(self.probes)
        next(p for p in probes if p["source"] == "b1")["identity"] = "a2"
        self.assertTrue(any("identity 'a2'" in p for p in self.problems(probes=probes)))

    def test_ambiguous_address_in_tenant_is_caught(self):
        intent = copy.deepcopy(INTENT)
        host(intent, "b1")["ipv4"] = "10.3.1.20"
        self.assertTrue(any("ambiguous" in p for p in self.problems(intent)))

    def test_missing_host_is_caught(self):
        intent = copy.deepcopy(INTENT)
        intent["attachments"] = [a for a in intent["attachments"] if a["id"] != "b2"]
        self.assertTrue(any("not an attachment" in p for p in self.problems(intent)))

    def test_new_tenant_without_probe_is_caught(self):
        # The curveball's real cause: a tenant nobody measured.
        intent = copy.deepcopy(INTENT)
        intent["tenants"].append({"id": "lab", "name": "New lab", "vlan": 40, "vni": 400,
                                  "ipv4_subnet": "10.3.3.0/24", "ipv6_prefix": "fd00:4903:3::/64"})
        self.assertIn("tenant 'lab' has no live service probe and no recorded exception",
                      self.problems(intent))

    def test_unprobed_tenant_needs_recorded_exception(self):
        self.assertIn("bms", service_inventory.UNMONITORED)
        problems = service_inventory.check(INTENT, self.probes, exceptions={})
        self.assertIn("tenant 'bms' has no live service probe and no recorded exception", problems)

    def test_stale_exceptions_are_caught(self):
        problems = service_inventory.coverage(INTENT, self.probes,
                                              exceptions={"bms": "x", "research": "x", "old": "x"})
        self.assertIn("exception for 'research', which is now probed: remove the exception", problems)
        self.assertIn("exception for 'old', which is not a tenant in the intent", problems)

    @unittest.skipUnless(shutil.which("yanglint"), "C1 validation needs yanglint")
    def test_check_file_validates_intent_first(self):
        ok, lines = service_inventory.check_file(ROOT / "intent/teras-hub.yaml")
        self.assertEqual((ok, lines), (True, []))
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.yaml"
            bad.write_text((ROOT / "intent/examples/bad-tenant-in-management.yaml").read_text())
            ok, lines = service_inventory.check_file(bad)
            self.assertFalse(ok)
            self.assertIn("intent is invalid", lines[0])


class MonitorStartupTests(unittest.TestCase):
    def test_serve_monitor_refuses_mismatched_probes(self):
        import argparse
        import secrets
        from automation.c4 import __main__ as c4
        from security.service import TOKEN_ENV
        parser = argparse.ArgumentParser()
        args = argparse.Namespace(port=8767, operator_token_file=None, recovery_token_file=None,
                                  intent=[], monitor=True, build=True, inject_failure=None,
                                  guarded_recovery_modes=None, monitor_share=None)
        with mock.patch.dict("os.environ", {TOKEN_ENV: secrets.token_urlsafe(32)}), \
                mock.patch.object(service_inventory, "check_file",
                                  return_value=(False, ["b1-b2-v4-tcp-8080: probes 10.3.1.20"])), \
                mock.patch.object(c4, "Runtime") as runtime, \
                self.assertRaises(SystemExit):
            c4.serve(args, parser)
        runtime.assert_not_called()   # refused before any lab or network write


class ValidateTimeoutTests(unittest.TestCase):
    def test_yanglint_timeout_is_a_clean_failure(self):
        with mock.patch.object(validate.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("yanglint", 1)):
            ok, message = validate.yang_check("{}", timeout=1)
        self.assertFalse(ok)
        self.assertIn("did not finish", message)


if __name__ == "__main__":
    unittest.main()
