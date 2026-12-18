"""Publish only test fixtures to this run's dedicated Docker volume."""
import sys
import time
from pathlib import Path
from uuid import uuid4

sys.path[:0] = ["/lab", "/lab/monitoring/tests"]
from test_live_exporter import build_snapshot
from monitoring.live_history import publish_snapshot
from monitoring.live_share import READER_GID, snapshot_share

root = Path("/monitor")
control = Path("/tmp/scenario")
ids = {field: uuid4().hex for field in ("lab_generation", "worker_generation")}
counts = {"partial": 8, "full": 16, "evicted": 17, "restored": 4}
with snapshot_share(root):
    publish_snapshot(root / "session.json", ids, shared_gid=READER_GID)
    while True:
        mode = control.read_text().strip() if control.exists() else "partial"
        snapshot = build_snapshot(ids, rounds=counts.get(mode, 8), age=25 if mode == "unavailable" else 0)
        if mode == "invalid":
            snapshot["history"]["entries"].pop()
        publish_snapshot(root / "status.json", snapshot, shared_gid=READER_GID)
        time.sleep(1)
