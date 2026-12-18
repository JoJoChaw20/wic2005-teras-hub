"""Instrument the existing lab startup and exercise one owned spine outage."""

import json
from pathlib import Path
import runpy
import shutil
import sys
import time

from automation.c4 import __main__ as cli
from automation.c4.runtime import Runtime
from topology.verify import ping


OUT = Path("/tmp/teras-phase5")
STALE = OUT / "stale.yaml"
BASELINE = Path("/lab/intent/teras-hub.yaml")
INVALID = Path("/lab/intent/examples/bad-tenant-in-management.yaml")
original_build = Runtime.build
original_main = cli.main


def fabric_and_reachability(lab, down=()):
    started = time.monotonic()
    fabric = lab.wait_routes(down=down)
    checks = {}
    for source in lab.plan["attachments"]:
        for destination in lab.plan["attachments"]:
            if source["id"] != destination["id"] and source["tenant"] == destination["tenant"]:
                for family in (4, 6):
                    ok, _ = ping(lab, source["id"], destination[f"ipv{family}"], family, count=1)
                    checks[f"{source['id']}->{destination['id']}/IPv{family}"] = ok
    assert all(checks.values()), checks
    return {"fabric": fabric, "same_tenant_pings": checks,
            "reached_expected_fabric_and_connectivity_s": round(time.monotonic() - started, 3)}


def build(runtime, name="baseline"):
    result = original_build(runtime, name)
    before = runtime.engine.state()
    baseline = fabric_and_reachability(runtime.lab)
    links = [row for row in runtime.lab.plan["links"] if row["spine"] == "s1"]
    assert links
    lowered = []
    try:
        for link in links:
            runtime.lab.cmd("s1", "ip", "link", "set", link["spine_port"], "down")
            lowered.append(link)
        failed = fabric_and_reachability(runtime.lab, [row["id"] for row in links])
    finally:
        for link in reversed(lowered):
            runtime.lab.cmd("s1", "ip", "link", "set", link["spine_port"], "up")
    restored = fabric_and_reachability(runtime.lab)
    after = runtime.engine.state()
    assert before["in_sync"] and after["in_sync"]
    assert after["observed_fingerprint"] == before["observed_fingerprint"]
    assert baseline["fabric"] == restored["fabric"] and baseline["fabric"] != failed["fabric"]
    observed = before["managed"]
    mappings = {key: value for key, value in observed.items()
                if ("/ovs-port/" in key and value.get("tag") is not None) or "/vxlan/" in key}
    assert {v["tag"] for v in mappings.values() if "tag" in v} == {10, 20, 30}
    assert {v["vni"] for v in mappings.values() if "vni" in v} == {100, 200, 300}
    (OUT / "fabric.json").write_text(json.dumps({
        "baseline": baseline, "spine_s1_down": failed, "restored": restored,
        "startup_write_attempts": len(runtime.engine.driver.writes), "harness_link_writes": 2 * len(links),
        "vlan_vxlan": mappings, "fingerprint_before": before["observed_fingerprint"],
        "fingerprint_restored": after["observed_fingerprint"],
        "endpoint_pids": {row["id"]: runtime.lab.nodes[row["id"]].pid for row in runtime.lab.plan["attachments"]},
    }, indent=2) + "\n")
    return result


def start():
    OUT.mkdir(mode=0o700)
    shutil.copyfile(BASELINE, STALE)
    sys.argv.extend(("--intent", f"phase5-stale={STALE}", "--intent", f"phase5-invalid={INVALID}"))
    return original_main()


Runtime.build = build
cli.main = start
runpy.run_path("/lab/evidence/c5-c6/phase3-run-01/bootstrap.py", run_name="__main__")
