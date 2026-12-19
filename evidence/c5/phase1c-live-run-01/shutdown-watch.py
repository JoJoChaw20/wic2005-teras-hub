"""Observe owned children and the shared publication during graceful shutdown."""
import json
import os
import time
from pathlib import Path

root = Path("/monitor")
out = Path("/tmp/phase1c-shutdown-observer.jsonl")
report = json.loads((root / "status.json").read_text())
owned = [report["worker_pid"], *report["listener_pids"]]
previous = None
while True:
    listed = [pid for pid in owned if Path("/proc", str(pid)).exists()]
    files = {name: (root / name).exists() for name in ("session.json", "status.json")}
    state = {"remaining_owned_pids": listed, "publication": files}
    if state != previous:
        with out.open("a") as log:
            log.write(json.dumps({"unix_time": time.time(), **state}) + "\n")
            log.flush()
            os.fsync(log.fileno())
        previous = state
    if not listed and not any(files.values()):
        break
    time.sleep(0.025)
