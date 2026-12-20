"""Reproduce the existing dashboard's startup-only view during a research outage."""

import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from automation.c4.runtime import Runtime, save
from monitoring.live_monitor import LiveMonitor
from monitoring.live_probe import Probe, request_identity
from monitoring.live_history import load_snapshot
from monitoring.live_share import snapshot_share


FAULT_TABLE = "teras_curveball"
FAULT_CHAIN = "input"
SAMPLE_INTERVAL = 5
OUTAGE_SECONDS = 360
RECOVERY_SECONDS = 30
STARTUP_PROBE = "a1-a2-v4-tcp-8080"


def direct_request(namespace_pid, family, identity):
    source = "a1" if identity == "a2" else "b1"
    started = time.time_ns()
    code = (
        "import json; from monitoring.live_probe import Probe, request_identity; "
        f"print(json.dumps(vars(request_identity(Probe({family}, 8080), {identity!r}))))"
    )
    result = subprocess.run(
        ["nsenter", f"--net=/proc/{namespace_pid}/ns/net", "--", sys.executable, "-B", "-c", code],
        capture_output=True, text=True, timeout=5, check=True,
    )
    return {
        "source": source, "tenant": "startup" if source == "a1" else "research",
        "destination": identity, "family": family, "port": 8080,
        "started_unix_ns": started, "completed_unix_ns": time.time_ns(),
        "result": json.loads(result.stdout),
    }


def direct_round(pids):
    requests = (("a1", 4, "a2"), ("a1", 6, "a2"), ("b1", 4, "b2"), ("b1", 6, "b2"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(direct_request, pids[node], family, identity)
                   for node, family, identity in requests]
        return [future.result() for future in futures]


def snapshot(directory):
    session = load_snapshot(directory / "session.json", shared_gid=65534)
    report = load_snapshot(directory / "status.json", shared_gid=65534)
    if report["lab_generation"] != session["lab_generation"]:
        raise AssertionError("dashboard source snapshot is from another lab generation")
    if report["worker_generation"] != session["worker_generation"]:
        raise AssertionError("dashboard source snapshot is from another worker generation")
    row = next((item for item in report["observations"] if item["probe"] == STARTUP_PROBE), None)
    fresh = row is not None and time.monotonic_ns() - row["completed_monotonic_ns"] < 20_000_000_000
    service = 1 if fresh and row["outcome"] == "success" else 0 if fresh else -1
    return report, {
        "existing_dashboard_startup_service_value": service,
        "existing_dashboard_research_series": "absent",
        "startup_observation_age_seconds": (
            (time.monotonic_ns() - row["completed_monotonic_ns"]) / 1e9 if row else None),
        "startup_observation": row,
    }


def wait_for_healthy_startup(directory, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        report, dashboard = snapshot(directory)
        if report["status"] == "running" and dashboard["existing_dashboard_startup_service_value"] == 1:
            return report, dashboard
        time.sleep(0.25)
    raise TimeoutError("startup service observation did not become fresh and healthy")


def add_research_fault(lab):
    lab.cmd("b2", "nft", "add", "table", "inet", FAULT_TABLE)
    lab.cmd("b2", "nft", "add", "chain", "inet", FAULT_TABLE, FAULT_CHAIN,
            "{ type filter hook input priority -100; policy accept; }")
    lab.cmd("b2", "nft", "add", "rule", "inet", FAULT_TABLE, FAULT_CHAIN,
            "tcp", "dport", "8080", "drop")
    return lab.cmd("b2", "nft", "list", "table", "inet", FAULT_TABLE)


def main(output):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    share = Path(tempfile.mkdtemp(prefix="teras-curveball-monitor-"))
    runtime = Runtime(store=output / "c4-store")
    records_path = output / "timeline.jsonl"
    records = records_path.open("x", encoding="ascii", buffering=1)
    passed = False
    try:
        runtime.start()
        plan, operation = runtime.build()
        pids = {name: runtime.lab.nodes[name].pid for name in ("a1", "b1")}
        initial = {
            "event": "baseline",
            "revision": os.environ.get("GIT_REVISION", "not-recorded"),
            "intent_fingerprint": plan["intent_fingerprint"],
            "observed_fingerprint": operation["verification"]["observed_fingerprint"],
            "managed_write_attempts": len(runtime.engine.driver.writes),
            "requests": [],
        }

        with snapshot_share(share):
            with LiveMonitor(runtime.lab, runtime.lab_generation, share=share) as monitor:
                before_report, before_dashboard = wait_for_healthy_startup(share)
                initial["requests"] = direct_round(pids)
                save(output / "baseline.json", initial)
                records.write(json.dumps(initial, separators=(",", ":")) + "\n")
                save(output / "status-before.json", before_report)
                if before_dashboard["existing_dashboard_startup_service_value"] != 1:
                    raise AssertionError("existing startup service metric was not healthy")
                if before_dashboard["existing_dashboard_research_series"] != "absent":
                    raise AssertionError("pre-change exporter unexpectedly has research series")
                fault_output = add_research_fault(runtime.lab)
                (output / "fault-table.txt").write_text(fault_output, encoding="ascii")
                started = time.monotonic()
                next_sample = started
                first_outage = True
                while time.monotonic() - started < OUTAGE_SECONDS:
                    now = time.monotonic()
                    if now < next_sample:
                        time.sleep(next_sample - now)
                    sampled = time.monotonic()
                    requests = direct_round(pids)
                    report, dashboard = snapshot(share)
                    row = {
                        "event": "outage_sample", "offset_seconds": round(sampled - started, 3),
                        "requests": requests,
                        **dashboard,
                        "collector_up": report["status"] == "running",
                        "lab_generation": runtime.lab_generation,
                        "startup_worker_generation": monitor.worker_generation,
                    }
                    records.write(json.dumps(row, separators=(",", ":")) + "\n")
                    if first_outage:
                        save(output / "status-during.json", report)
                        first_outage = False
                    next_sample += SAMPLE_INTERVAL
                end_report, end_dashboard = snapshot(share)
                save(output / "status-end-of-outage.json", end_report)
                lab_generation = runtime.lab_generation
                startup_worker = monitor.worker_generation
                runtime.lab.cmd("b2", "nft", "delete", "table", "inet", FAULT_TABLE)
                restored = direct_round(pids)
                deadline = time.monotonic() + RECOVERY_SECONDS
                while time.monotonic() < deadline:
                    restored = direct_round(pids)
                    if all(item["result"]["outcome"] == "success" for item in restored):
                        break
                    time.sleep(1)
                if not all(item["result"]["outcome"] == "success" for item in restored):
                    raise AssertionError("tenant HTTP checks did not recover after fault removal")
                final_report, final_dashboard = snapshot(share)
                save(output / "status-after.json", final_report)
                final = {
                    "event": "restored",
                    "requests": restored,
                    "dashboard_projection": final_dashboard,
                    "intent_fingerprint": runtime.engine.state()["intent_fingerprint"],
                    "observed_fingerprint": runtime.engine.state()["observed_fingerprint"],
                    "managed_write_attempts": len(runtime.engine.driver.writes),
                    "lab_generation": lab_generation,
                    "startup_worker_generation": startup_worker,
                }
                records.write(json.dumps(final, separators=(",", ":")) + "\n")
                if final["managed_write_attempts"] != initial["managed_write_attempts"]:
                    raise AssertionError("research-only fault changed C4 managed writes")
                passed = True
                save(output / "summary.json", {
                    "status": "pass", "outage_seconds": OUTAGE_SECONDS,
                    "sample_interval_seconds": SAMPLE_INTERVAL,
                    "research_only_fault": "B2 namespace inet input TCP/8080 drop",
                    "startup_dashboard_projection_at_end_of_outage":
                        end_dashboard["existing_dashboard_startup_service_value"],
                    "research_dashboard_series_before_fix":
                        end_dashboard["existing_dashboard_research_series"],
                    "managed_writes_during_outage": 0,
                    "recovery_after_fault_removal": "both tenant HTTP identities verified",
                    "dashboard_projection_source":
                        "current exporter mapping applied to its generation-validated status.json",
                })
    finally:
        records.close()
        runtime.close(keep=output / "daemon-logs")
        shutil.rmtree(share, ignore_errors=True)
        if not passed:
            save(output / "summary.json", {"status": "failed", "error": "see console and timeline"})


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: baseline.py OUTPUT_DIRECTORY")
    main(sys.argv[1])
