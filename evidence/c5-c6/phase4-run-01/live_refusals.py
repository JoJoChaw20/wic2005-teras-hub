"""Exercise guarded refusals in a fresh isolated lab without changing policy."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from bootstrap import LAB, MODES, mode
from live_check import ROOT_PREFIX, SNAPSHOT, ledger, state, writes
from fault_rule10 import readback


def evaluate(snapshot):
    python = """
import json
import sys
from pathlib import Path
from automation.c4.auth import read_token_file
from monitoring.live_history import load_snapshot
from monitoring.live_share import READER_GID
from recovery.live_observer import ROOT, Observer, ReadOnlyC4
from recovery.models import Policy
from recovery.safeguards import load_settings
client = ReadOnlyC4(read_token_file(Path('/tmp/teras-phase3-reader/recovery')), 8767)
observer = Observer(load_settings(ROOT / 'recovery/config/recovery.json'),
                    Policy.from_intent(ROOT / 'intent/teras-hub.yaml'), client.read,
                    lambda: load_snapshot(Path(sys.argv[1]), shared_gid=READER_GID), guarded=True)
print(json.dumps(observer.decide()))
"""
    result = subprocess.check_output(ROOT_PREFIX + [sys.executable, "-B", "-c", python, str(snapshot)],
                                     text=True, timeout=10)
    return json.loads(result)


def verify(reason, snapshot=SNAPSHOT):
    record = evaluate(snapshot)
    assert record["reason"] == reason and not record["mutation_submitted"], record
    print(json.dumps(record), flush=True)


def main():
    initial = writes()
    initial_state = readback()
    assert initial == 125 and not ledger()
    verify("recovery_disabled")
    try:
        MODES.write_text('{"recovery_enabled":"true"}')
        verify("mode_unavailable")
        mode(enabled=True, manual_change=True)
        verify("manual_change")
        mode(enabled=True)
        verify("monitoring_unavailable", "/monitor/no-such-snapshot.json")
        raw = SNAPSHOT.read_bytes()
        stale = Path("/tmp/teras-phase3-reader/stale.json")
        stale.write_bytes(raw)
        os.chown(stale, 0, 65534)
        stale.chmod(0o640)
        wait = (json.loads(raw)["expires_monotonic_ns"] - time.monotonic_ns()) / 1e9
        time.sleep(max(0, wait) + 0.1)
        verify("monitoring_stale", stale)
        live = state()
        argv = Path(f"/proc/{live['worker_pid']}/cmdline").read_bytes().split(b"\0")
        assert b"monitoring.live_probe" in argv and live["worker_generation"].encode() in argv
        os.kill(live["worker_pid"], signal.SIGTERM)
        for _ in range(40):
            if state()["status"] == "failed":
                break
            time.sleep(0.2)
        assert state()["status"] == "failed"
        verify("monitoring_unavailable")
        current = readback()
        assert current["observed_fingerprint"] == initial_state["observed_fingerprint"]
        assert writes() == initial and not ledger()
        print(json.dumps({"managed_write_attempts_before": initial, "managed_write_attempts_after": writes(),
                          "protected_operations": len(ledger()), "worker": state()["reason"],
                          "mode_file": str(LAB / "protected-modes.json")}), flush=True)
    finally:
        mode()


if __name__ == "__main__":
    main()
