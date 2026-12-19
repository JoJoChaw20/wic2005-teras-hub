import json

import runpy
import subprocess
import sys
from pathlib import Path

from monitoring.live_history import load_snapshot, validate_history

ref = runpy.run_path("/lab/evidence/c5/phase1a-live-run-02/check.py")
share = Path("/monitor")
state = ref["c4_state"]()
raw = json.loads((share / "status.json").read_text())
print(json.dumps({"check": "managed_state", "fingerprints": ref["fingerprints"](state),
                  "in_sync": state["in_sync"], "operations": ref["operations"](),
                  "endpoints": ref["endpoint_network"](raw["namespace_pids"])}), flush=True)
if sys.argv[1] == "state":
    sys.exit(0)
session = json.loads((share / "session.json").read_text())
history = validate_history(load_snapshot(share / "status.json", shared_gid=65534), **session)
assert raw["schema_version"] == 2 and state["in_sync"]
token = Path("/tmp/phase1a-token").stat()
assert token.st_mode & 0o777 == 0o600
print(json.dumps({"check": "token", "mode": oct(token.st_mode & 0o777),
                  "uid": token.st_uid, "gid": token.st_gid}))
worker = ref["process_status"](raw["worker_pid"])
c4 = ref["process_status"](int(worker["PPid"]))
zebras = subprocess.check_output(["pgrep", "-a", "zebra"], text=True).splitlines()
assert c4["Umask"] == "0022" and len(zebras) == 5
print(json.dumps({"check": "c4_process", "c4": c4, "zebras": zebras}))
ref["inventory"](raw)
ref["validate_snapshot"](raw)
assert ref["direct_probes"](raw["namespace_pids"])
print(json.dumps({"check": "share", "session": session,
    "history_last_sequence": history.last_sequence,
    "entries": len(history.entries), "evicted": history.evicted_through_sequence}))


