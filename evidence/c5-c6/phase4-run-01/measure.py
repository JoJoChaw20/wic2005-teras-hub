"""Derive the timeline directly from the sanitized live acceptance records."""

import json
from pathlib import Path


def main():
    evidence = Path(__file__).resolve().parent
    raw = (evidence / "live-results.txt").read_bytes()
    text = raw.decode("utf-16" if raw.startswith(b"\xff\xfe") else "utf-8-sig")
    rows = [json.loads(line) for line in text.splitlines() if line.startswith("{")]
    fault, = (row for row in rows if row["check"] == "authorized_fault")
    restoration, = (row for row in rows if row["check"] == "verified_restoration")
    record = restoration["record"]
    assert record["status"] == "verified" and record["writes"] == 1
    first_failure = next(row for row in restoration["actual_fault_observations"]
                         if row["outcome"] in ("failed", "timeout") and row["connected"] is False)
    threshold = next(row["event"] for row in rows if row["check"] == "scheduler_event"
                     and row["event"].get("eligible_failures", 0) >= 3
                     and row["event"].get("observed_fingerprint") == record["observed_fingerprint"])
    milestones = dict(
        fault_started=fault["started_unix_ns"],
        fault_returned=fault["returned_unix_ns"],
        first_confirmed_failure=first_failure["completed_unix_ns"],
        threshold_probe_completed=record["failure_evidence"]["threshold_failure_unix_ns"],
        scheduler_threshold_observed=threshold["timestamp_unix_ns"],
        received=record["received_at_unix_ns"],
        admitted=record["admitted_at_unix_ns"],
        first_managed_write_attempt=record["first_write_attempt_unix_ns"],
        last_managed_write_attempt=record["last_write_attempt_unix_ns"],
        post_verification_completed=record["completed_at_unix_ns"],
    )
    start = milestones["fault_started"]
    output = dict(operation_id=record["operation_id"], timestamps_unix_ns=milestones,
                  elapsed_since_fault_start_ms={key: round((stamp - start) / 1e6, 3)
                                                for key, stamp in milestones.items()},
                  protected_operation_ms=round((milestones["post_verification_completed"]
                                                - milestones["received"]) / 1e6, 3),
                  intentional_fault_writes=fault["fault_write_attempts"], recovery_operations=1,
                  c4_recovery_writes=record["writes"],
                  post_operation_controls=record["verification"]["post_operation_controls"]["checks"])
    data = json.dumps(output, indent=2) + "\n"
    (evidence / "timing.json").write_text(data, encoding="ascii")
    print(data, end="")


if __name__ == "__main__":
    main()
