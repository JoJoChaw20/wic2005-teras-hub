"""One exact, separately counted fault in the dedicated Phase 4 demo lab."""

import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import time


LAB = Path("/tmp/teras-phase4-lab")
TOKEN = Path("/tmp/teras-phase2a/recovery")
COOKIE = "0xc300000a0000"


def readback():
    for _ in range(12):
        conn = http.client.HTTPConnection("127.0.0.1", 8767, timeout=5)
        try:
            conn.request("GET", "/recovery/state", headers={"Authorization": "Bearer " + TOKEN.read_text("ascii")})
            reply = conn.getresponse()
            state = json.loads(reply.read())
            if reply.status == 200:
                state.pop("ticket", None)
                return state
            if state.get("error") != "writer_busy":
                break
        finally:
            conn.close()
        time.sleep(0.2)
    raise RuntimeError("protected C4 readback unavailable")


def inject():
    if os.geteuid() or not LAB.is_dir() or set(os.listdir("/sys/class/net")) != {"lo"}:
        raise RuntimeError("fault harness requires the dedicated network-none lab")
    state = readback()
    if state["scope"] != "in_sync" or state["admission_enabled"] is not True or state["observation_safety"]:
        raise RuntimeError("fault harness requires a healthy and explicitly enabled lab")
    socket, = Path("/tmp").glob("teras-c2-*/l1/br-policy.mgmt")
    cmd = ["ovs-ofctl", "-O", "OpenFlow13", "--timeout=3"]
    target = f"unix:{socket}"
    dump = subprocess.check_output(cmd + ["--no-stats", "dump-flows", target], text=True, timeout=3)
    line, = (flow.strip() for flow in dump.splitlines() if re.search(rf"^\s*cookie={COOKIE},", flow))
    match, actions = line.split(" actions=", 1)
    fields = [field.strip() for field in match.split(",")]
    table = next((field for field in fields if field.startswith("table=")), "table=0")
    requirements = ("priority=30000", "tcp", "nw_src=10.3.1.10",
                    "nw_dst=10.3.1.20", "tp_dst=8080")
    if (table != "table=0" or not all(value in fields for value in requirements)
            or not re.fullmatch(r"output:\d+", actions)):
        raise RuntimeError(f"fault harness could not verify approved forward flow: {line}")
    with (LAB / "fault-attempt.jsonl").open("x") as log:
        started = {"fault_write_attempts": 1, "cookie": COOKIE, "started_unix_ns": time.time_ns()}
        log.write(json.dumps(started) + "\n")
        log.flush()
        os.fsync(log.fileno())
        selector = ",".join(fields).replace(f"cookie={COOKIE},", f"cookie={COOKIE}/0xffffffffffffffff,", 1)
        if "table=0" not in fields:
            selector = "table=0," + selector
        subprocess.run(cmd + ["--bundle", "--strict", "del-flows", target, selector], check=True, timeout=4)
        returned = {**started, "returned_unix_ns": time.time_ns()}
        log.write(json.dumps(returned) + "\n")
        return returned


if __name__ == "__main__":
    print(json.dumps(inject()), flush=True)
