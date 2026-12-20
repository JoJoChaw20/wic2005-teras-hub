"""Own the B1 research probe process and publish its validated observations."""

import json
import os
import selectors
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from uuid import uuid4

from monitoring.live_history import MAX_SNAPSHOT_BYTES, publish_snapshot
from monitoring.live_probe import (
    MAX_AGE_NS, MAX_FRAME, PIPE_BACKPRESSURE_EXIT, advance_completion, clock_sample, completion,
)
from monitoring.live_share import READER_GID, RESEARCH_SESSION_FILE, RESEARCH_STATUS_FILE
from monitoring.research_history import (
    HISTORY_CAPACITY, RESEARCH_PROBES, SCHEMA_VERSION,
)
from monitoring.research_probe import decode


PROCESS_STOP_SECONDS = 3


class ResearchMonitor:
    def __init__(self, lab, lab_generation, directory, share=None):
        self.lab = lab
        self.lab_generation = lab_generation
        self.directory = directory
        self.share = share
        self.worker_generation = uuid4().hex
        self.worker = None
        self.collector = None
        self.stop = threading.Event()
        self.pending = b""
        self.sequence = 0
        self.previous = clock_sample()
        self.entries = deque(maxlen=HISTORY_CAPACITY)
        self.latest = {}
        self.cleanup_failed = False
        self.path = (share or directory) / RESEARCH_STATUS_FILE

    def start(self):
        publish_snapshot((self.share or self.directory) / RESEARCH_SESSION_FILE, {
            "lab_generation": self.lab_generation,
            "worker_generation": self.worker_generation,
        }, shared_gid=READER_GID if self.share is not None else None)
        with (self.directory / "research-worker.log").open("wb") as log:
            self.worker = self.lab.nodes["b1"].popen(
                [sys.executable, "-u", "-m", "monitoring.research_probe",
                 self.lab_generation, self.worker_generation],
                stdout=subprocess.PIPE, stderr=log,
            )
        self.publish("starting")
        self.collector = threading.Thread(target=self.collect, name="teras-research-collector")
        self.collector.start()

    def feed(self, chunk):
        lines = (self.pending + chunk).split(b"\n")
        self.pending = lines.pop()
        if len(self.pending) >= MAX_FRAME:
            raise ValueError("oversized partial research observation")
        for line in lines:
            entry = decode(line, self.sequence + 1, self.lab_generation,
                           self.worker_generation, self.previous)
            self.sequence += 1
            self.previous = advance_completion(self.previous, entry)
            self.latest[entry["probe"]] = entry
            self.entries.append(entry)
        return bool(lines)

    def expires_ns(self):
        if len(self.latest) != len(RESEARCH_PROBES):
            return None
        return min(row["completed_monotonic_ns"] for row in self.latest.values()) + MAX_AGE_NS

    def publish(self, status, reason=None):
        active = status in ("starting", "running")
        report = {
            "schema_version": SCHEMA_VERSION,
            "status": status,
            "reason": reason,
            "lab_generation": self.lab_generation,
            "worker_generation": self.worker_generation,
            "worker_pid": self.worker.pid,
            "worker_returncode": self.worker.returncode,
            "last_sequence": self.sequence,
            "expires_monotonic_ns": self.expires_ns() if status == "running" else None,
            "history": list(self.entries) if active else [],
        }
        data_size = len(json.dumps(report, allow_nan=False, separators=(",", ":")).encode("ascii"))
        if data_size > MAX_SNAPSHOT_BYTES:
            raise ValueError("research snapshot exceeds its byte limit")
        publish_snapshot(self.path, report, shared_gid=READER_GID if self.share is not None else None)

    def collect(self):
        reason = "research_collector_error"
        try:
            with self.worker.stdout as pipe, selectors.DefaultSelector() as selector:
                selector.register(pipe, selectors.EVENT_READ)
                while not self.stop.is_set():
                    if self.worker.poll() is not None:
                        reason = "research_worker_exited"
                        break
                    expiry = self.expires_ns()
                    if expiry is not None and time.monotonic_ns() >= expiry:
                        reason = "research_observations_expired"
                        break
                    if not selector.select(0.2):
                        continue
                    chunk = os.read(pipe.fileno(), MAX_FRAME * 4)
                    if not chunk:
                        reason = "truncated_research_observation" if self.pending else "research_pipe_closed"
                        break
                    if self.feed(chunk):
                        status = "running" if len(self.latest) == len(RESEARCH_PROBES) else "starting"
                        self.publish(status)
                if self.stop.is_set():
                    reason = None
        except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
            reason = "invalid_research_observation"
            print(f"Research monitor rejected observation ({type(error).__name__}): {error}",
                  file=sys.stderr, flush=True)
        try:
            self.publish("stopped" if reason is None else "failed", reason)
        except OSError:
            self.cleanup_failed = True
            print("Research monitor status unavailable", file=sys.stderr, flush=True)
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
        if reason is not None and self.worker.poll() == PIPE_BACKPRESSURE_EXIT:
            reason = "research_pipe_backpressure"

    def close(self):
        self.stop.set()
        if self.worker is not None and self.worker.poll() is None:
            self.worker.terminate()
        if self.worker is not None:
            try:
                self.worker.wait(timeout=PROCESS_STOP_SECONDS)
            except subprocess.TimeoutExpired:
                self.worker.kill()
                self.worker.wait(timeout=PROCESS_STOP_SECONDS)
            if self.worker.stdout is not None:
                self.worker.stdout.close()
        if self.collector is not None:
            self.collector.join(timeout=PROCESS_STOP_SECONDS + 1)
            if self.collector.is_alive():
                self.cleanup_failed = True
        if self.worker is not None and self.worker.poll() is None:
            self.cleanup_failed = True
        if self.worker is not None:
            try:
                self.publish("stopped")
            except OSError:
                self.cleanup_failed = True
        if self.cleanup_failed:
            raise RuntimeError("research monitoring processes did not shut down cleanly")
