"""Explicit opt-in C5 scheduler for the protected rule-10 contract."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import stat
import tempfile
from threading import Event
import time
from uuid import uuid4

from automation.c4.auth import read_token_file
from monitoring.live_history import load_snapshot
from monitoring.live_share import READER_GID
from recovery.c4_adapter import OutcomeUnknown, ProtectedC4
from recovery.live_observer import ROOT, Observer, ReadOnlyC4
from recovery.models import Policy
from recovery.safeguards import load_settings


class GuardedScheduler:
    def __init__(self, client, observer, state, persist, emit):
        self.client, self.observer, self.state, self.persist, self.emit = client, observer, state, persist, emit
        self.previous = None

    def reconcile(self, operation):
        try:
            record = self.client.lookup(operation, time.monotonic() + 3)
        except (OSError, ValueError):
            record = None
        if not record or record["status"] in ("admitted", "executing"):
            self.emit({"event": "reconciliation_pending", "operation_id": operation})
            return False
        return self.finish(record)

    def finish(self, record):
        status = record["status"]
        self.emit({"event": "protected_operation", **record})
        if status == "verified" and self.client.verification(record) is None:
            return False
        if status not in ("verified", "rejected"):
            return False
        self.state["pending"] = None
        self.persist(self.state)
        return True

    def tick(self, readback):
        if self.state["pending"]:
            return self.reconcile(self.state["pending"])
        decision = self.observer.decide()
        key = tuple(decision.get(field) for field in ("reason", "observed_fingerprint", "lab_generation",
                                                     "worker_generation", "eligible_failures"))
        if key != self.previous:
            self.emit({**decision, "mode": "guarded", "event": "decision"})
            self.previous = key
        state = readback()
        if (decision["reason"] != "verification_evidence_unavailable"
                or state.get("guarded_candidate_ready") is not True
                or any(decision.get(field) != state.get(field) for field in
                       ("lab_generation", "intent_fingerprint", "observed_fingerprint"))):
            return True
        distinct = [decision[field] for field in ("lab_generation", "worker_generation",
                                                   "observed_fingerprint", "tcp_probe_sequence")]
        if distinct == self.state["last"]:
            return True
        operation = uuid4().hex
        deadline = time.monotonic() + 20
        request = self.client.prepare(state, operation, deadline)
        self.state.update(pending=operation, last=distinct)
        self.persist(self.state)
        self.emit({"event": "protected_submission", "operation_id": operation})
        try:
            record = self.client.submit(request, deadline + 1)
        except OutcomeUnknown:
            return self.reconcile(operation)
        return self.finish(record)


@contextmanager
def journal(directory):
    import fcntl

    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("guarded scheduler requires a private owner-only directory")
    fd = os.open(directory / "scheduler.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    path = directory / "scheduler.json"
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def persist(state):
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=directory, delete=False) as out:
                try:
                    json.dump(state, out)
                    out.flush()
                    os.fsync(out.fileno())
                    os.replace(out.name, path)
                    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                finally:
                    Path(out.name).unlink(missing_ok=True)

        if path.exists():
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "r",
                           encoding="ascii") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError("invalid scheduler journal")
                state = json.loads(stream.read(4097))
        else:
            state = {"pending": None, "last": None}
            persist(state)
        if type(state) is not dict or state.keys() != {"pending", "last"}:
            raise ValueError("invalid scheduler journal")
        yield state, persist
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable-guarded-recovery", required=True, action="store_true")
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--state-directory", required=True, type=Path)
    parser.add_argument("--snapshot", type=Path, default=Path("/monitor/status.json"))
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())

    def emit(event):
        print(json.dumps({"timestamp_unix_ns": time.time_ns(), **event}), flush=True)

    readback = {}
    try:
        token = read_token_file(args.token_file)
        reader = ReadOnlyC4(token, args.port, timeout=6)
        client = ProtectedC4(token, port=args.port)
        settings = load_settings(ROOT / "recovery/config/recovery.json")
        baseline = Policy.from_intent(ROOT / "intent/teras-hub.yaml")

        def read():
            readback.clear()
            readback.update(reader.read())
            return readback

        observer = Observer(settings, baseline, read, lambda: load_snapshot(args.snapshot, shared_gid=READER_GID),
                            guarded=True)
        with journal(args.state_directory) as (state, persist):
            scheduler = GuardedScheduler(client, observer, state, persist, emit)
            while not stop.is_set():
                start = time.monotonic()
                if not scheduler.tick(lambda: readback):
                    emit({"event": "automatic_recovery_halted", "operation_id": state["pending"]})
                    return 1
                cadence = 0.5 if readback.get("scope") == "exact_missing_rule_10" else settings.check_interval
                stop.wait(max(0, cadence - (time.monotonic() - start)))
    except (OSError, ValueError, RuntimeError):
        emit({"event": "automatic_recovery_halted", "reason": "configuration_or_execution_unavailable"})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
