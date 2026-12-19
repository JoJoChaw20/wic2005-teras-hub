"""Bounded read-only sampling of the dedicated Phase 4 monitoring lab."""

import json
import time
from pathlib import Path

from monitoring.live_history import load_snapshot, validate_history
from monitoring.live_probe import completion
from monitoring.live_share import READER_GID, SESSION_FILE, STATUS_FILE


def main():
    share = Path("/monitor")
    session = load_snapshot(share / SESSION_FILE, shared_gid=READER_GID)
    counter = Path("/tmp/teras-phase2a/managed-write-attempts")

    def snapshot(after_sequence=None):
        report = load_snapshot(share / STATUS_FILE, shared_gid=READER_GID)
        return validate_history(report, **session, after_sequence=after_sequence)

    started = time.monotonic()
    first = snapshot().last_sequence
    writes = len(counter.read_bytes().splitlines())
    cursor = first
    previous = None
    largest_clock_delta_ns = 0
    next_report = 0
    while True:
        history = snapshot(after_sequence=cursor)
        for row in history.entries:
            if row["sequence"] <= cursor:
                continue
            expected = "timeout" if row["port"] == 8081 else "success"
            if (row["outcome"] != expected
                    or row["port"] == 8080 and (row["identity"] != "a2" or row["connected"] is not True)
                    or row["port"] == 8081 and row["connected"] is not False):
                raise RuntimeError(f"unexpected healthy-control result at sequence {row['sequence']}")
            current = completion(row)
            if previous is not None:
                largest_clock_delta_ns = max(largest_clock_delta_ns, abs(
                    (current[1] - current[0]) - (previous[1] - previous[0])
                ))
            previous = current
        cursor = history.last_sequence
        elapsed = time.monotonic() - started
        finished = cursor - first >= 8000
        timed_out = elapsed >= 3200
        current_writes = len(counter.read_bytes().splitlines())
        if current_writes != writes:
            raise RuntimeError(f"managed write counter changed from {writes} to {current_writes}")
        if elapsed >= next_report or finished or timed_out:
            print(json.dumps({
                "utc_unix_ns": time.time_ns(), "elapsed_seconds": round(elapsed, 3),
                "initial_sequence": first, "last_sequence": cursor, "observations": cursor - first,
                "evicted_through_sequence": history.evicted_through_sequence,
                "largest_clock_delta_ns": largest_clock_delta_ns,
                "managed_write_attempts": current_writes, "target_met": finished,
                "timed_out": timed_out,
            }), flush=True)
            next_report += 60
        if finished or timed_out:
            return 0 if finished else 1
        time.sleep(2)


if __name__ == "__main__":
    raise SystemExit(main())
