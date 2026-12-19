"""Compare the before/after protected state and preserve normalized response evidence."""
import json
from pathlib import Path

OUT = Path(__file__).parent


def rows(filename):
    data = (OUT / filename).read_bytes()
    raw = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    # Threaded stdout occasionally placed complete JSON objects on one line.
    # Keep the original bytes and decode each object independently.
    decoder = json.JSONDecoder()
    pending = raw.lstrip()
    result = []
    while pending:
        item, end = decoder.raw_decode(pending)
        result.append(item)
        pending = pending[end:].lstrip()
    return result


statuses = rows("endpoint-results.jsonl")
(OUT / "endpoint-statuses.json").write_text(json.dumps(statuses, indent=2) + "\n", encoding="utf-8")
assert all(row["result"]["status"] == row["result"]["expected"] for row in statuses if "status" in row["result"])
parallel = [row["result"]["status"] for row in statuses if row["check"].startswith("parallel")]
assert sorted(parallel) == [200] * 6 + [403] * 6
before, after, restart = [next(row["result"] for row in rows(name) if row["check"] == "managed_state")
                         for name in ("first-managed-before.jsonl", "first-managed-after.jsonl", "restarted.jsonl")]
for field in ("intent_fingerprint", "observed_fingerprint", "in_sync", "endpoints"):
    assert before[field] == after[field] == restart[field], field
assert before["driver_attempts"] == after["driver_attempts"]
assert all(before["operation_sha256"][key] == after["operation_sha256"][key]
           for key in before["operations"])
assert all(after["operation_sha256"][key] == restart["operation_sha256"][key]
           for key in after["operations"])
assert len(before["operations"]) == 1 and len(after["operations"]) == 3 and len(restart["operations"]) == 4
assert all(restart["generation"][key] != after["generation"][key] for key in restart["generation"])
for generation in ("first", "second"):
    last = rows(generation + "-shutdown.jsonl")[-1]
    assert last["remaining_owned_pids"] == [] and not any(last["publication"].values())
    assert (OUT / (generation + "-after-stop.txt")).read_text(encoding="utf-8-sig").strip() == "false 0 0"
report = {
    "intent": before["intent_fingerprint"], "observed": before["observed_fingerprint"],
    "endpoints_unchanged": True,
    "first_build_attempts": before["driver_attempts"],
    "attempts_after_first_generation_verification": after["driver_attempts"],
    "restart_build_attempts": restart["driver_attempts"],
    "first_build_operation": before["operations"],
    "operator_no_op_operations_added": sorted(set(after["operations"]) - set(before["operations"])),
    "operator_only_restart_build_operation": sorted(set(restart["operations"]) - set(after["operations"])),
    "concurrent_operator_success": parallel.count(200), "concurrent_recovery_denied": parallel.count(403),
    "new_monitor_generations": True, "both_shutdowns_reaped": True,
}
(OUT / "managed-comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, indent=2))
