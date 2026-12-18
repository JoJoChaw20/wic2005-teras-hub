"""Generate synthetic histories in a test-only Docker volume."""
import sys
import time
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, "/lab")
sys.path.insert(0, "/lab/monitoring/tests")
from test_live_exporter import build_snapshot
from monitoring.live_history import publish_snapshot
from monitoring.live_probe import Result
from monitoring.live_share import READER_GID, snapshot_share

share = Path("/monitor")
control = Path("/tmp/phase1c-fixture-mode")
ids = {name: uuid4().hex for name in ("lab_generation", "worker_generation")}
cases = {
    "service": {(4, 8080): Result("failed", connected=False)},
    "policy": {(4, 8081): Result("success", identity="a2", connected=True)},
    "identity": {(6, 8080): Result("unexpected_identity", identity="b2", connected=True)},
}
with snapshot_share(share):
    while True:
        mode = control.read_text().strip() if control.exists() else "healthy"
        session = dict(ids)
        if mode == "other-generation":
            session["worker_generation"] = "a" * 32
        if mode == "missing":
            (share / "session.json").unlink(missing_ok=True)
        else:
            publish_snapshot(share / "session.json", session, shared_gid=READER_GID)
        data = build_snapshot(ids, age=25 if mode == "stale" else 0, overrides=cases.get(mode))
        if mode == "malformed":
            data = {"synthetic_invalid_schema": True}
        publish_snapshot(share / "status.json", data, shared_gid=READER_GID)
        if mode == "bad-mode":
            (share / "status.json").chmod(0o644)
        time.sleep(2)
