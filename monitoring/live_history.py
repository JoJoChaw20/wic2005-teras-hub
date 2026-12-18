"""Atomic history publication and a read-only reader for the local C4 lab."""

import json
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from monitoring.live_probe import (
    GENERATION, MAX_AGE_NS, MAX_FRAME, PROBES, Probe, clock_sample, clocks_agree,
    advance_completion, completion, unique_fields, validate_observation,
)


SCHEMA_VERSION = 2
HISTORY_CAPACITY = 96
MAX_SNAPSHOT_BYTES = (HISTORY_CAPACITY + len(PROBES)) * MAX_FRAME + 4096
RECOVERY_PROBE = Probe(4, 8080).labels()["probe"]
SNAPSHOT_FIELDS = {
    "schema_version", "status", "reason", "lab_generation", "worker_generation",
    "worker_pid", "listener_pids", "worker_returncode", "listener_returncodes", "cleanup_failed",
    "namespace_pids", "last_sequence", "expires_monotonic_ns", "observations", "history",
}
HISTORY_FIELDS = {"valid", "capacity", "first_sequence", "evicted_through_sequence", "entries"}


class HistoryError(ValueError):
    """The snapshot cannot prove the requested live history."""


class HistoryUnavailable(HistoryError):
    """No current validated history is available."""


@dataclass(frozen=True)
class HistorySnapshot:
    lab_generation: str
    worker_generation: str
    first_sequence: int
    last_sequence: int
    evicted_through_sequence: int
    expires_monotonic_ns: int
    entries: tuple[Mapping, ...]
    observations: tuple[Mapping, ...]


def publish_snapshot(path, report, *, shared_gid=None):
    data = json.dumps(report, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"
    if len(data) > MAX_SNAPSHOT_BYTES:
        raise ValueError("monitor snapshot exceeds its byte limit")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".status-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            if shared_gid is not None:
                os.fchown(stream.fileno(), 0, shared_gid)
                os.fchmod(stream.fileno(), 0o640)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load_snapshot(path, *, shared_gid=None, max_bytes=MAX_SNAPSHOT_BYTES):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            mode = stat.S_IMODE(info.st_mode)
            permitted = (not mode & 0o077 if shared_gid is None else
                         (info.st_uid, info.st_gid, mode) == (0, shared_gid, 0o640))
            if not stat.S_ISREG(info.st_mode) or not permitted:
                raise HistoryError("monitor snapshot must be a private regular file")
            if info.st_size > max_bytes:
                raise HistoryError("monitor snapshot exceeds its byte limit")
            data = stream.read(max_bytes + 1)
    except OSError as error:
        raise HistoryUnavailable("monitor snapshot unavailable") from error
    if len(data) > max_bytes:
        raise HistoryError("monitor snapshot exceeds its byte limit")
    try:
        return json.loads(data.decode("ascii"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as error:
        raise HistoryError("malformed monitor snapshot") from error


def read_history(path, *, lab_generation, worker_generation, after_sequence=None):
    """Validate one atomic snapshot tied to the caller's current lab and worker.

    A cursor is the last global sequence already processed in those generations.
    The result contains the entire retained suffix. Consumers can select newer rows.
    """
    return validate_history(load_snapshot(path), lab_generation=lab_generation,
                            worker_generation=worker_generation, after_sequence=after_sequence)


def validate_history(report, *, lab_generation, worker_generation, after_sequence=None):
    if not all(type(value) is str and GENERATION.fullmatch(value)
               for value in (lab_generation, worker_generation)):
        raise HistoryError("expected live generations are required")
    if type(report) is not dict or report.keys() != SNAPSHOT_FIELDS or type(report["schema_version"]) is not int:
        raise HistoryError("invalid monitor snapshot schema")
    if report["schema_version"] != SCHEMA_VERSION:
        raise HistoryError("unsupported monitor snapshot schema")
    if (report.get("lab_generation"), report.get("worker_generation")) != (lab_generation, worker_generation):
        raise HistoryError("monitor generation changed")
    history = report["history"]
    if (report["status"] != "running" or report["reason"] is not None
            or report["cleanup_failed"] is not False or report["worker_returncode"] is not None
            or report["listener_returncodes"] != [None] * 8
            or type(history) is not dict or history.keys() != HISTORY_FIELDS or history["valid"] is not True):
        raise HistoryError("monitor history unavailable")
    listeners, namespaces = report["listener_pids"], report["namespace_pids"]
    if (type(listeners) is not list or len(listeners) != 8
            or type(namespaces) is not dict or namespaces.keys() != {"a1", "a2", "b1", "b2"}
            or any(type(pid) is not int or pid <= 1 for pid in
                   (report["worker_pid"], *listeners, *namespaces.values()))):
        raise HistoryError("invalid monitor process metadata")

    first = history["first_sequence"]
    last = report["last_sequence"]
    evicted = history["evicted_through_sequence"]
    capacity = history["capacity"]
    entries = history["entries"]
    if (any(type(value) is not int for value in (first, last, evicted, capacity))
            or capacity != HISTORY_CAPACITY or last < len(PROBES)
            or evicted != max(0, last - capacity) or first != evicted + 1
            or type(entries) is not list or len(entries) != last - evicted):
        raise HistoryError("invalid retained sequence range")
    if after_sequence is not None:
        if type(after_sequence) is not int or not 0 <= after_sequence <= last:
            raise HistoryError("invalid history cursor")
        if after_sequence < evicted:
            raise HistoryError("reader lagged behind retained history")

    now = clock_sample()
    latest = {}
    previous = None
    for sequence, entry in enumerate(entries, first):
        try:
            index = sequence - first
            earlier = completion(entries[index - 4]) if sequence % len(PROBES) == 0 and index >= 4 else None
            validate_observation(entry, sequence, lab_generation, worker_generation, previous, now, earlier)
        except ValueError as error:
            raise HistoryError(f"invalid history at sequence {sequence}: {error}") from error
        previous = advance_completion(previous, entry)
        latest[entry["probe"]] = entry

    expected = [latest[probe.labels()["probe"]] for probe in PROBES]
    observations = report["observations"]
    if (type(observations) is not list or len(observations) != len(expected)
            or any(type(row) is not dict or row.keys() != entry.keys()
                   or any(type(row[key]) is not type(value) or row[key] != value for key, value in entry.items())
                   for row, entry in zip(observations, expected))):
        raise HistoryError("latest observations disagree with retained history")
    expires = min(completion(entry)[0] for entry in expected) + MAX_AGE_NS
    if type(report["expires_monotonic_ns"]) is not int or report["expires_monotonic_ns"] != expires:
        raise HistoryError("invalid snapshot expiry")
    checked_at = clock_sample()
    if checked_at[0] >= expires:
        raise HistoryUnavailable("monitor snapshot expired")
    if not clocks_agree(now, checked_at):
        raise HistoryError("monitor clock changed")
    return HistorySnapshot(
        lab_generation, worker_generation, first, last, evicted, expires,
        tuple(map(MappingProxyType, entries)), tuple(map(MappingProxyType, expected)),
    )


def tcp_history(snapshot, settings):
    """Project the approved IPv4 probe into failure_tail's input tuple."""
    now = clock_sample()
    if now[0] >= snapshot.expires_monotonic_ns or not clocks_agree(completion(snapshot.entries[-1]), now):
        raise HistoryError("monitor snapshot expired or clock changed")
    max_age_ns = settings.max_sample_age * 1_000_000_000
    if snapshot.evicted_through_sequence and any(
        current - oldest < max_age_ns for oldest, current in zip(completion(snapshot.entries[0]), now)
    ):
        raise HistoryError("retention does not prove the complete freshness window")
    probes = tuple(entry for entry in snapshot.entries if entry["probe"] == RECOVERY_PROBE)
    if any(current - latest >= max_age_ns for latest, current in zip(completion(probes[-1]), now)):
        raise HistoryError("approved TCP observation is stale")
    return tuple(tcp_observation(entry) for entry in probes)


def tcp_observation(entry):
    from recovery.models import TcpObservation

    status = -1
    if entry["outcome"] == "success":
        status = 1
    elif entry["outcome"] in ("failed", "timeout") and entry["connected"] is False:
        status = 0
    return TcpObservation(entry["probe_sequence"], entry["completed_unix_ns"] / 1e9, status)
