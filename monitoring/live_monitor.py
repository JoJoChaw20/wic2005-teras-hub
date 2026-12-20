"""Lifecycle-owned listeners and management-side collection for the C4 lab."""

import json
import os
import selectors
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from uuid import uuid4

from comparison.probes import HTTP, listener_ready
from monitoring.live_history import HISTORY_CAPACITY, SCHEMA_VERSION, publish_snapshot
from monitoring.live_share import READER_GID, SESSION_FILE, STATUS_FILE
from monitoring.research_monitor import ResearchMonitor
from monitoring.live_probe import (
    ADDRESSES, MAX_AGE_NS, MAX_FRAME, PIPE_BACKPRESSURE_EXIT, PORTS, PROBES,
    ObservationRejected, advance_completion, clock_sample, completion, decode,
)


class ObservationStream:
    def __init__(self, lab_generation, worker_generation, started):
        self.lab_generation = lab_generation
        self.worker_generation = worker_generation
        self.previous = started
        self.sequence = 0
        self.pending = b""
        self.latest = {}
        self.entries = deque(maxlen=HISTORY_CAPACITY)

    def feed(self, chunk):
        lines = (self.pending + chunk).split(b"\n")
        self.pending = lines.pop()
        if len(self.pending) >= MAX_FRAME:
            raise ObservationRejected("oversized partial observation")
        for line in lines:
            earlier = completion(self.entries[-4]) if self.sequence % len(PROBES) == 5 else None
            entry = decode(line, self.sequence + 1, self.lab_generation, self.worker_generation,
                           self.previous, earlier)
            self.sequence += 1
            self.previous = advance_completion(self.previous, entry)
            self.latest[entry["probe"]] = entry
            self.entries.append(entry)
        return bool(lines)

    def expires_ns(self):
        oldest = min((entry["completed_monotonic_ns"] for entry in self.latest.values()),
                     default=self.previous[0])
        return oldest + MAX_AGE_NS

    def history(self, status):
        available = status in ("starting", "running")
        return {
            "valid": status == "running",
            "capacity": HISTORY_CAPACITY,
            "first_sequence": self.entries[0]["sequence"] if available and self.entries else None,
            "evicted_through_sequence": self.sequence - len(self.entries),
            "entries": list(self.entries) if available else [],
        }


PROCESS_STOP_SECONDS = 3
EOF_GRACE_SECONDS = 0.25


def wait_for_processes(processes):
    deadline = time.monotonic() + PROCESS_STOP_SECONDS
    pending = []
    for process in processes:
        try:
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pending.append(process)
    return pending


class LiveMonitor:
    def __init__(self, lab, lab_generation, share=None, *, guarded=False):
        self.lab = lab
        self.lab_generation = lab_generation
        self.share = share
        self.probe_options = ["guarded"] if guarded else []
        self.worker_generation = uuid4().hex
        self.listeners = []
        self.worker = None
        self.collector = None
        self.research = None
        self.stop = threading.Event()
        self.path = None
        self.cleanup_failed = False

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc):
        self.close()

    def start(self):
        attachments = {item["id"]: item for item in self.lab.plan["attachments"]}
        for name, tenant in (("a1", "startup"), ("a2", "startup"), ("b2", "research")):
            if name not in attachments or attachments[name]["tenant"] != tenant:
                raise ValueError("live monitoring requires the approved endpoint attachments")
        for name in ("a2", "b2"):
            if any(attachments[name][f"ipv{family}"] != address for family, address in ADDRESSES.items()):
                raise ValueError("live monitoring requires the approved overlapping addresses")

        directory = Path(tempfile.mkdtemp(prefix="monitoring-", dir=self.lab.temp))
        self.path = (self.share or directory) / STATUS_FILE
        if self.share is not None:
            publish_snapshot(self.share / SESSION_FILE, {
                "lab_generation": self.lab_generation, "worker_generation": self.worker_generation,
            }, shared_gid=READER_GID)
        self.namespace_pids = {name: self.lab.nodes[name].pid for name in ("a1", "a2", "b1", "b2")}
        self.start_listeners(directory)
        self.stream = ObservationStream(self.lab_generation, self.worker_generation, clock_sample())
        with (directory / "worker.log").open("wb") as log:
            # The same Mininet node.popen primitive as Lab.spawn(), with an
            # anonymous stdout pipe owned by this lifecycle instead of a log.
            self.worker = self.lab.nodes["a1"].popen(
                [sys.executable, "-u", "-m", "monitoring.live_probe", self.lab_generation,
                 self.worker_generation, *self.probe_options],
                stdout=subprocess.PIPE, stderr=log,
            )
        self.publish("starting")
        self.collector = threading.Thread(target=self.collect, name="teras-monitoring-collector")
        self.collector.start()
        self.research = ResearchMonitor(self.lab, self.lab_generation, directory, self.share)
        self.research.start()

    def start_listeners(self, directory):
        logs = []
        for name in ("a2", "b2"):
            for family, address in ADDRESSES.items():
                for port in PORTS:
                    log = directory / f"{name}-v{family}-{port}.log"
                    process = self.lab.spawn(name, [sys.executable, "-c", HTTP, name, str(port), address], log)
                    self.listeners.append(process)
                    logs.append(log)
        deadline = time.monotonic() + 10
        while True:
            exited = [log.stem for process, log in zip(self.listeners, logs) if process.poll() is not None]
            if exited:
                raise RuntimeError(f"monitoring listener startup failed: {', '.join(exited)}")
            if all(listener_ready(log) for log in logs):
                return
            if time.monotonic() >= deadline:
                raise RuntimeError("monitoring listeners did not become ready within 10 seconds")
            time.sleep(0.05)

    def publish(self, status, reason=None):
        available = status in ("starting", "running")
        report = {
            "schema_version": SCHEMA_VERSION, "status": status, "reason": reason,
            "lab_generation": self.lab_generation, "worker_generation": self.worker_generation,
            "worker_pid": self.worker.pid, "listener_pids": [process.pid for process in self.listeners],
            "worker_returncode": self.worker.returncode,
            "listener_returncodes": [process.returncode for process in self.listeners],
            "cleanup_failed": self.cleanup_failed,
            "namespace_pids": self.namespace_pids, "last_sequence": self.stream.sequence,
            "expires_monotonic_ns": self.stream.expires_ns() if available else None,
            "observations": list(self.stream.latest.values()) if available else [],
            "history": self.stream.history(status),
        }
        publish_snapshot(self.path, report, shared_gid=READER_GID if self.share is not None else None)

    def collect(self):
        reason = "collector_error"
        rejection = None
        try:
            with self.worker.stdout as pipe, selectors.DefaultSelector() as selector:
                selector.register(pipe, selectors.EVENT_READ)
                reason = self.collect_until_stopped(selector, pipe)
        except ObservationRejected as exc:
            reason = "invalid_observation"
            rejection = str(exc)
        except (ValueError, RecursionError):
            reason = "invalid_observation"
            rejection = "unclassified observation validation error"
        except OSError:
            pass
        # Invalidate before waiting. The collector owns process cleanup once
        # it starts. close() only signals and joins it.
        self.publish_terminal(reason)
        try:
            if reason in ("pipe_closed", "truncated_observation"):
                try:
                    self.worker.wait(timeout=EOF_GRACE_SECONDS)
                except subprocess.TimeoutExpired:
                    pass  # A process can close stdout while still running.
            self.stop_owned_processes()
        except (OSError, RuntimeError):
            self.cleanup_failed = True
            print("C5 monitor process cleanup failed", file=sys.stderr, flush=True)
        if reason in ("worker_exited", "pipe_closed") and self.worker.returncode == PIPE_BACKPRESSURE_EXIT:
            reason = "pipe_backpressure"
        self.publish_terminal(reason)
        if rejection is not None:
            sequence = self.stream.sequence
            try:
                print(json.dumps({
                    "event": "observation_rejected",
                    "reason": rejection,
                    "last_sequence": sequence,
                    "expected_sequence": sequence + 1,
                    "expected_probe": PROBES[sequence % len(PROBES)].labels()["probe"],
                    "worker_generation": self.worker_generation,
                }), file=sys.stderr, flush=True)
            except OSError:
                pass  # A logging failure cannot change the terminal status.

    def publish_terminal(self, reason):
        if self.stop.is_set():
            reason = None
        try:
            self.publish("stopped" if reason is None else "failed", reason)
        except OSError:
            print("C5 collector status unavailable", file=sys.stderr, flush=True)
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass  # The previous atomic snapshot still has a fixed expiry.

    def collect_until_stopped(self, selector, pipe):
        while not self.stop.is_set():
            if any(process.poll() is not None for process in self.listeners):
                return "listener_exited"
            if self.worker.poll() is not None:
                return "worker_exited"
            if time.monotonic_ns() >= self.stream.expires_ns():
                return "observations_expired"
            if not selector.select(0.2):
                continue
            chunk = os.read(pipe.fileno(), MAX_FRAME * 4)
            if not chunk:
                return "truncated_observation" if self.stream.pending else "pipe_closed"
            if self.stream.feed(chunk):
                status = "running" if len(self.stream.latest) == len(PROBES) else "starting"
                self.publish(status)
        return None

    def close(self):
        self.stop.set()
        research_error = None
        if self.research is not None:
            try:
                self.research.close()
            except RuntimeError as error:
                research_error = error
        if self.collector is None or self.collector.ident is None:
            self.stop_owned_processes()
            if research_error is not None:
                raise research_error
            return
        self.collector.join(timeout=2 * PROCESS_STOP_SECONDS + EOF_GRACE_SECONDS + 2)
        if self.collector.is_alive() or self.cleanup_failed:
            raise RuntimeError("monitoring processes did not shut down cleanly")
        if research_error is not None:
            raise research_error

    def stop_owned_processes(self):
        processes = list(reversed(self.listeners))
        if self.worker is not None:
            processes.insert(0, self.worker)
            self.worker.stdout.close()
        for process in processes:
            if process.poll() is None:
                process.terminate()
        pending = wait_for_processes(processes)
        for process in pending:
            if process.poll() is None:
                process.kill()
        if wait_for_processes(pending):
            raise RuntimeError("unable to reap owned monitoring processes")
