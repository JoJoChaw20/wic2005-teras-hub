"""Phase 1B acceptance checks run inside the dedicated lab."""

import json
import math
import runpy
import sys
import time
from pathlib import Path

from monitoring.live_history import (
    HISTORY_CAPACITY, MAX_SNAPSHOT_BYTES, RECOVERY_PROBE, HistoryError,
    publish_snapshot, read_history, tcp_history,
)
from monitoring.live_probe import CLOCK_TOLERANCE_NS, MAX_AGE_NS, PROBES, clock_sample
from recovery.detector import fresh
from recovery.safeguards import failure_tail, load_settings
from types import SimpleNamespace


LAB_ROOT = Path("/lab")
SETTINGS = load_settings(LAB_ROOT / "recovery/config/recovery.json")
OLD_RUNNING = Path("/tmp/phase1b-previous-running.json")
NS = 1_000_000_000
# Reuse the accepted, read-only state, namespace, and process checks from Phase 1A.
REFERENCE = runpy.run_path(str(LAB_ROOT / "evidence/c5/phase1a-live-run-02/check.py"))
report = REFERENCE["report"]
snapshot_path = REFERENCE["monitor_path"]


def current_ids(raw):
    return {key: raw[key] for key in ("lab_generation", "worker_generation")}


def read_revision(path, ids, cursor=None):
    """Associate observations and byte length with the exact atomic file read."""
    for _ in range(50):
        before = path.read_bytes()
        history = read_history(path, **ids, after_sequence=cursor)
        if before == path.read_bytes():
            raw = json.loads(before)
            assert current_ids(raw) == ids
            assert raw["last_sequence"] == history.last_sequence
            return raw, history, len(before)
    raise AssertionError("Could not capture a stable atomic revision")


def assert_projected(raw, history):
    series = tcp_history(history, SETTINGS)
    entries = [entry for entry in history.entries if entry["probe"] == RECOVERY_PROBE]
    assert len(series) == len(entries) and series
    for item, entry in zip(series, entries):
        assert item.sequence == entry["probe_sequence"]
        expected_at = entry["completed_unix_ns"] / NS
        assert abs(item.at - expected_at) <= math.ulp(expected_at)
        assert item.status == 1 and entry["identity"] == "a2"
    now = time.time()
    evidence = SimpleNamespace(tcp_history=series, tcp_at=series[-1].at, tcp_up=series[-1].status)
    assert not failure_tail(evidence, now, SETTINGS)
    assert raw["observations"][1]["sequence"] == entries[-1]["sequence"]
    report("ipv4_8080_projection", [
        {"global_sequence": row["sequence"], "probe_sequence": item.sequence,
         "completed_unix_seconds": item.at, "status": item.status}
        for row, item in zip(entries, series)
    ])


def startup():
    REFERENCE["startup"]()
    path = snapshot_path()
    ids = current_ids(json.loads(path.read_text()))
    raw, history, size = read_revision(path, ids)
    assert raw["schema_version"] == 2 and history.first_sequence == 1
    report("verified_startup_history", {"raw_snapshot": raw, "bytes": size})
    assert_projected(raw, history)


def intervals(history, size):
    mono, wall = clock_sample()
    entries = history.entries
    durations = {}
    for entry in entries:
        assert entry["duration_ns"] == entry["completed_monotonic_ns"] - entry["started_monotonic_ns"]
        durations.setdefault(entry["probe"], []).append(entry["duration_ns"] / 1e6)
    starts = [entry["started_monotonic_ns"] for entry in entries if (entry["sequence"] - 1) % len(PROBES) == 0]
    oldest = entries[0]["completed_monotonic_ns"]
    clock_skew = max(abs((wall - e["completed_unix_ns"]) - (mono - e["completed_monotonic_ns"]))
                     for e in entries)
    assert clock_skew <= CLOCK_TOLERANCE_NS
    return {
        "bytes": size, "maximum_bytes": MAX_SNAPSHOT_BYTES, "count": len(entries),
        "first": history.first_sequence, "last": history.last_sequence,
        "evicted_through": history.evicted_through_sequence,
        "retained_span_seconds": (entries[-1]["completed_monotonic_ns"] - oldest) / NS,
        "oldest_history_age_seconds": (mono - oldest) / NS,
        "oldest_latest_age_seconds": (mono - (history.expires_monotonic_ns - MAX_AGE_NS)) / NS,
        "older_than_recovery_window_count": sum(
            not fresh(row["completed_unix_ns"] / NS, wall / NS, SETTINGS.max_sample_age) for row in entries
        ),
        "older_than_display_window_count": sum(mono - row["completed_monotonic_ns"] >= MAX_AGE_NS for row in entries),
        "max_wall_monotonic_disagreement_ms": clock_skew / 1e6,
        "round_start_intervals_seconds": [(right - left) / NS for left, right in zip(starts, starts[1:])],
        "probe_durations_ms": {probe: {"count": len(data), "min": min(data), "max": max(data)}
                               for probe, data in durations.items()},
    }


def normal():
    path = snapshot_path()
    ids = current_ids(json.loads(path.read_text()))
    before = REFERENCE["c4_state"]()
    before_ops = REFERENCE["operations"]()
    assert before["in_sync"] and len(before_ops) == 1
    raw, first, size = read_revision(path, ids)
    publish_snapshot(OLD_RUNNING, raw)
    network = REFERENCE["endpoint_network"](raw["namespace_pids"])
    report("before_endpoint_network", network)
    report("first_revision", {"last": first.last_sequence, "bytes": size,
                              "fingerprints": REFERENCE["fingerprints"](before), "operations": before_ops})

    time.sleep(14)
    raw, slow, size = read_revision(path, ids, first.last_sequence)
    newer = [dict(e) for e in slow.entries if e["sequence"] > first.last_sequence]
    assert len(newer) >= 12
    latest_set = {entry["sequence"] for entry in slow.observations}
    missed = [entry["sequence"] for entry in newer if entry["sequence"] not in latest_set]
    assert missed and newer[0]["sequence"] == first.last_sequence + 1
    report("slow_reader", {
        "previous_cursor": first.last_sequence, "new_cursor": slow.last_sequence,
        "new_count": len(newer), "missed_by_latest_only": missed, "new_observations": newer,
    })
    report("slow_reader_timing", intervals(slow, size))

    previous = slow
    reached_capacity = None
    deadline = time.monotonic() + 270
    while time.monotonic() < deadline:
        raw, current, size = read_revision(path, ids, previous.last_sequence)
        previous_rows = {row["sequence"]: row for row in previous.entries}
        assert all(previous_rows[row["sequence"]] == row for row in current.entries
                   if row["sequence"] in previous_rows)
        assert len(current.entries) <= HISTORY_CAPACITY and size <= MAX_SNAPSHOT_BYTES
        assert current.evicted_through_sequence == max(0, current.last_sequence - HISTORY_CAPACITY)
        if current.last_sequence != previous.last_sequence:
            report("retention_progress", {"first": current.first_sequence, "last": current.last_sequence,
                                          "evicted": current.evicted_through_sequence,
                                          "count": len(current.entries), "bytes": size})
        if len(current.entries) == HISTORY_CAPACITY and reached_capacity is None:
            reached_capacity = current.last_sequence
        if (reached_capacity is not None and current.last_sequence >= reached_capacity + 12
                and current.evicted_through_sequence > first.last_sequence):
            break
        previous = current
        time.sleep(1)
    else:
        raise AssertionError("History did not evict the initial cursor before deadline")
    report("full_capacity_snapshot", raw)
    report("full_capacity_timing", intervals(current, size))
    assert len(current.entries) == HISTORY_CAPACITY
    assert_projected(raw, current)

    try:
        read_history(path, **ids, after_sequence=first.last_sequence)
    except HistoryError as error:
        assert str(error) == "reader lagged behind retained history"
        report("expired_cursor_rejected", {"cursor": first.last_sequence, "error": str(error)})
    else:
        raise AssertionError("Reader accepted an evicted cursor")
    _, resumed, _ = read_revision(path, ids, current.last_sequence - 6)
    report("current_cursor", {"after_sequence": current.last_sequence - 6,
                              "new_sequences": [row["sequence"] for row in resumed.entries
                                                if row["sequence"] > current.last_sequence - 6]})
    after_network = REFERENCE["endpoint_network"](raw["namespace_pids"])
    report("after_endpoint_network", after_network)
    assert after_network == network
    REFERENCE["network_equal"](before, REFERENCE["c4_state"]())
    assert REFERENCE["operations"]() == before_ops
    report("normal_operations_unchanged", before_ops)


def complete():
    """Finish the live checks after the preserved projection-oracle assertion."""
    original = Path(__file__).with_name("normal-history.txt").read_text(encoding="utf-16").splitlines()
    records = {row["check"]: row["result"] for line in original if line.startswith("{")
               for row in [json.loads(line)]}
    original_full = records["full_capacity_snapshot"]
    ids = current_ids(original_full)
    path = snapshot_path()
    raw, current, size = read_revision(path, ids)
    assert current.last_sequence >= original_full["last_sequence"]
    assert len(current.entries) == HISTORY_CAPACITY
    report("completion_revision_timing", intervals(current, size))
    assert_projected(raw, current)
    cursor = records["first_revision"]["last"]
    try:
        read_history(path, **ids, after_sequence=cursor)
    except HistoryError as error:
        assert str(error) == "reader lagged behind retained history"
        report("expired_cursor_rejected", {"cursor": cursor, "error": str(error)})
    else:
        raise AssertionError("Reader accepted an evicted cursor")
    cursor = current.last_sequence - 6
    _, resumed, _ = read_revision(path, ids, cursor)
    accepted = [row["sequence"] for row in resumed.entries if row["sequence"] > cursor]
    assert accepted == list(range(cursor + 1, resumed.last_sequence + 1))
    report("current_cursor", {"after_sequence": cursor, "new_sequences": accepted})
    after_net = REFERENCE["endpoint_network"](raw["namespace_pids"])
    report("after_endpoint_network", after_net)
    assert after_net == records["before_endpoint_network"]
    fingerprints = REFERENCE["fingerprints"](REFERENCE["c4_state"]())
    assert fingerprints == records["first_revision"]["fingerprints"]
    report("before_and_after_fingerprints", {"before": records["first_revision"]["fingerprints"],
                                             "after": fingerprints})
    ops = REFERENCE["operations"]()
    assert ops == records["first_revision"]["operations"]
    report("normal_operations_unchanged", ops)


def failure(kind):
    path = snapshot_path()
    ids = current_ids(json.loads(path.read_text()))
    REFERENCE["failure"](kind)
    raw = json.loads(path.read_text())
    assert raw["status"] == "failed" and not raw["history"]["valid"]
    assert not raw["history"]["entries"] and not raw["observations"]
    assert raw["expires_monotonic_ns"] is None and current_ids(raw) == ids
    try:
        read_history(path, **ids)
    except HistoryError as error:
        assert str(error) == "monitor history unavailable"
        report("failed_history_rejected", {"error": str(error), "terminal": raw})
    else:
        raise AssertionError("Failed history accepted")
    time.sleep(1)
    later = json.loads(path.read_text())
    assert later == raw and not Path(f"/proc/{later['worker_pid']}").exists()
    report("no_automatic_restart", ids)


def restart():
    REFERENCE["restart"]()
    old = json.loads(OLD_RUNNING.read_text())
    path = snapshot_path()
    new_ids = current_ids(json.loads(path.read_text()))
    assert all(old[key] != value for key, value in new_ids.items())
    _, current, _ = read_revision(path, new_ids)
    assert current.first_sequence == 1 and current.evicted_through_sequence == 0
    for candidate, supplied_ids in (
        (OLD_RUNNING, new_ids), (path, current_ids(old)),
    ):
        try:
            read_history(candidate, **supplied_ids)
        except HistoryError as error:
            assert str(error) == "monitor generation changed"
        else:
            raise AssertionError("Cross-generation history accepted")
    report("generation_isolation", {"old": current_ids(old), "new": new_ids,
                                    "first_sequence": current.first_sequence, "last": current.last_sequence})
    original_log = Path(__file__).with_name("normal-history.txt").read_text(encoding="utf-16")
    baseline = next(json.loads(line)["result"]["fingerprints"] for line in original_log.splitlines()
                    if line.startswith('{"check": "first_revision",'))
    after = REFERENCE["fingerprints"](REFERENCE["c4_state"]())
    report("restart_fingerprint_comparison", {"before": baseline, "after": after})
    assert after == baseline


def watch_shutdown():
    path = snapshot_path()
    initial = json.loads(path.read_text())
    owned = [initial["worker_pid"], *initial["listener_pids"]]
    c4_pid = REFERENCE["process_status"](initial["worker_pid"])["PPid"]
    previous = None
    deadline = time.monotonic() + 20
    with Path("/tmp/phase1b-shutdown.jsonl").open("w", buffering=1) as output:
        while time.monotonic() < deadline:
            try:
                raw = json.loads(path.read_text())
            except FileNotFoundError:
                raw = {}
            history = raw.get("history") or {}
            state = {
                "status": raw.get("status"), "reason": raw.get("reason"),
                "history_valid": history.get("valid"), "entries": len(history.get("entries", [])),
                "observations": len(raw.get("observations", [])),
                "worker_returncode": raw.get("worker_returncode"),
                "listener_returncodes": raw.get("listener_returncodes"),
                "owned_pids_present": [pid for pid in owned if Path(f"/proc/{pid}").exists()],
                "c4_task_ids": sorted(task.name for task in Path(f"/proc/{c4_pid}/task").glob("*")),
            }
            if state != previous:
                output.write(json.dumps(state) + "\n")
                previous = state
            if not raw and not state["owned_pids_present"]:
                break
            time.sleep(.002)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode in ("worker", "listener"):
        failure(mode)
    else:
        {"startup": startup, "normal": normal, "complete": complete,
         "restart": restart, "watch_shutdown": watch_shutdown}[mode]()
