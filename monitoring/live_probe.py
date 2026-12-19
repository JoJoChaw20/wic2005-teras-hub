"""Fixed A1 probes and their live observation protocol."""

import errno
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass


ADDRESSES = {4: "10.3.1.20", 6: "fd00:4903:1::20"}
PORTS = (8080, 8081)
PROBE_TIMEOUT = 2
ROUND_PAUSE = 2
MAX_FRAME = 1024  # Includes the newline; below Linux PIPE_BUF.
MAX_RESPONSE = 1024
MAX_AGE_NS = 20_000_000_000
CLOCK_TOLERANCE_NS = 250_000_000
PIPE_BACKPRESSURE_EXIT = 3
GENERATION = re.compile(r"[0-9a-f]{32}")
OUTCOMES = {"success", "failed", "timeout", "unknown", "invalid", "unexpected_identity", "infrastructure_failure"}
FAILED_CONNECTION = {errno.ECONNREFUSED, errno.ECONNRESET}
UNREACHABLE_NETWORK = {errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EADDRNOTAVAIL, errno.ENETDOWN}


@dataclass(frozen=True)
class Probe:
    family: int
    port: int | None

    def labels(self):
        kind = "icmp" if self.port is None else f"tcp-{self.port}"
        return {
            "probe": f"a1-a2-v{self.family}-{kind}",
            "source": "a1", "tenant": "startup", "destination": "a2",
            "family": self.family, "address": ADDRESSES[self.family], "port": self.port,
        }


PROBES = tuple(Probe(family, port) for family in ADDRESSES for port in (None, *PORTS))


@dataclass(frozen=True)
class Result:
    outcome: str
    rtt_ms: float | None = None
    identity: str | None = None
    connected: bool | None = None


def observe_icmp(probe):
    try:
        result = subprocess.run(
            ["ping", f"-{probe.family}", "-n", "-c", "1", "-W", "1", "-w", "1",
             ADDRESSES[probe.family]],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT,
            env={**os.environ, "LC_ALL": "C"},
        )
    except subprocess.TimeoutExpired:
        return Result("timeout")
    except OSError:
        return Result("unknown")
    if result.returncode:
        return Result("failed" if result.returncode == 1 else "unknown")
    match = re.search(r"\btime[=<]([0-9]+(?:\.[0-9]+)?) ms", result.stdout)
    return Result("success", float(match[1])) if match else Result("invalid")


def remaining(deadline):
    budget = deadline - time.monotonic()
    if budget <= 0:
        raise TimeoutError
    return budget


def request_identity(probe, identity="a2"):
    deadline = time.monotonic() + PROBE_TIMEOUT
    address = ADDRESSES[probe.family]
    host = f"[{address}]" if probe.family == 6 else address
    family = socket.AF_INET if probe.family == 4 else socket.AF_INET6
    connected = False
    try:
        with socket.socket(family, socket.SOCK_STREAM) as conn:
            conn.settimeout(remaining(deadline))
            conn.connect((address, probe.port))
            connected = True
            conn.settimeout(remaining(deadline))
            conn.sendall(f"GET / HTTP/1.0\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode("ascii"))
            response = bytearray()
            while len(response) <= MAX_RESPONSE:
                conn.settimeout(remaining(deadline))
                data = conn.recv(MAX_RESPONSE + 1 - len(response))
                if not data:
                    break
                response.extend(data)
    except TimeoutError:
        return Result("timeout", connected=connected)
    except OSError as error:
        if error.errno in UNREACHABLE_NETWORK:
            return Result("infrastructure_failure", connected=connected)
        return Result("failed" if error.errno in FAILED_CONNECTION else "unknown", connected=connected)
    headers, separator, body = response.partition(b"\r\n\r\n")
    status = headers.split(b"\r\n", 1)[0].split()
    if len(response) > MAX_RESPONSE or not separator or len(status) < 2:
        return Result("invalid", connected=True)
    if status[0] not in (b"HTTP/1.0", b"HTTP/1.1") or status[1] != b"200":
        return Result("invalid", connected=True)
    if body == identity.encode("ascii"):
        return Result("success", identity=identity, connected=True)
    return Result("unexpected_identity", identity="b2" if body == b"b2" else None, connected=True)


def clock_sample():
    return time.monotonic_ns(), time.time_ns()


def encode(probe, result, sequence, lab_generation, worker_generation, *, started, completed):
    record = {
        **probe.labels(), **vars(result),
        "sequence": sequence, "lab_generation": lab_generation, "worker_generation": worker_generation,
        "probe_sequence": (sequence - 1) // len(PROBES) + 1,
        "started_monotonic_ns": started[0], "started_unix_ns": started[1],
        "completed_monotonic_ns": completed[0], "completed_unix_ns": completed[1],
        "duration_ns": completed[0] - started[0],
    }
    frame = json.dumps(record, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"
    if len(frame) > MAX_FRAME:
        raise ValueError("oversized observation")
    return frame


class ObservationRejected(ValueError):
    """A fixed diagnostic that contains no data from the worker frame."""


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ObservationRejected("duplicate observation field")
    return fields


def decode(frame, sequence, lab_generation, worker_generation, previous, parallel_after=None):
    if not 0 < len(frame) < MAX_FRAME:
        raise ObservationRejected("invalid observation size")
    try:
        record = json.loads(frame.decode("ascii"), object_pairs_hook=unique_fields)
    except ObservationRejected:
        raise
    except (ValueError, RecursionError):
        raise ObservationRejected("invalid observation encoding") from None
    now = clock_sample()
    validate_observation(record, sequence, lab_generation, worker_generation, previous, now, parallel_after)
    if now[0] - record["completed_monotonic_ns"] >= MAX_AGE_NS:
        raise ObservationRejected("stale pipe observation")
    return record


def clocks_agree(older, newer):
    mono_elapsed = newer[0] - older[0]
    wall_elapsed = newer[1] - older[1]
    return abs(mono_elapsed - wall_elapsed) <= CLOCK_TOLERANCE_NS


def completion(record):
    return record["completed_monotonic_ns"], record["completed_unix_ns"]


def advance_completion(previous, record):
    current = completion(record)
    return current if previous is None or current[0] > previous[0] else previous


def validate_observation(record, sequence, lab_generation, worker_generation, previous, now, parallel_after=None):
    probe = PROBES[(sequence - 1) % len(PROBES)]
    expected = {
        **probe.labels(), "sequence": sequence, "probe_sequence": (sequence - 1) // len(PROBES) + 1,
        "lab_generation": lab_generation, "worker_generation": worker_generation,
    }
    additional = {"outcome", "rtt_ms", "identity", "connected", "duration_ns",
                  "started_unix_ns", "started_monotonic_ns", "completed_unix_ns", "completed_monotonic_ns"}
    if type(record) is not dict or record.keys() != expected.keys() | additional:
        raise ObservationRejected("invalid observation fields")
    if any(type(record[key]) is not type(value) or record[key] != value for key, value in expected.items()):
        raise ObservationRejected("invalid observation stream")
    started = record["started_monotonic_ns"], record["started_unix_ns"]
    completed = completion(record)
    # The guarded worker can overlap the two expected-denial probes. Only the
    # final IPv6 8081 observation can overlap the preceding entries of a round.
    if any(type(stamp) is not int for stamp in (*started, *completed)):
        raise ObservationRejected("invalid observation timestamp type")
    overlaps_denial = (probe == PROBES[-1] and previous is not None
                       and all(prior - start < 7 * 1_000_000_000 for start, prior in zip(started, previous))
                       and (parallel_after is None or all(start >= earliest for start, earliest in
                            zip(started, parallel_after))))
    if any(not 0 < start <= end <= current for start, end, current in zip(started, completed, now)):
        raise ObservationRejected("invalid observation timestamp range")
    if previous is not None and not overlaps_denial and any(
            start < prior or end <= prior for start, end, prior in zip(started, completed, previous)):
        raise ObservationRejected("invalid observation timestamp order")
    if type(record["duration_ns"]) is not int or record["duration_ns"] != completed[0] - started[0]:
        raise ObservationRejected("invalid observation timestamp duration")
    if not clocks_agree(started, completed):
        raise ObservationRejected("invalid observation timestamp: clocks disagree during probe")
    if not clocks_agree(completed, now):
        raise ObservationRejected("invalid observation timestamp: clocks disagree at validation")
    if previous is not None and not clocks_agree(previous, started):
        raise ObservationRejected("invalid observation timestamp: clocks disagree between probes")
    outcome, rtt, identity = (record[key] for key in ("outcome", "rtt_ms", "identity"))
    if type(outcome) is not str or outcome not in OUTCOMES:
        raise ObservationRejected("invalid observation outcome")
    connected = record["connected"]
    if probe.port is None:
        if connected is not None:
            raise ObservationRejected("unexpected TCP connection state")
    elif type(connected) is not bool or (outcome in {"success", "unexpected_identity", "invalid"} and not connected):
        raise ObservationRejected("invalid TCP connection state")
    if probe.port is None and outcome == "success":
        if type(rtt) not in (int, float) or not 0 <= rtt <= PROBE_TIMEOUT * 1000 or not math.isfinite(rtt):
            raise ObservationRejected("invalid ICMP RTT")
    elif rtt is not None:
        raise ObservationRejected("unexpected RTT")
    if probe.port is not None and outcome == "success":
        valid_identity = identity == "a2"
    elif probe.port is not None and outcome == "unexpected_identity":
        valid_identity = identity is None or identity == "b2"
    else:
        valid_identity = identity is None and outcome != "unexpected_identity"
    if not valid_identity:
        raise ObservationRejected("invalid observation identity")


def terminate(signum, frame):
    raise SystemExit(0)


def sample(probe):
    started = clock_sample()
    result = observe_icmp(probe) if probe.port is None else request_identity(probe)
    return started, result, clock_sample()


def main(lab_generation, worker_generation, cadence="standard"):
    if not all(GENERATION.fullmatch(value) for value in (lab_generation, worker_generation)):
        raise ValueError("invalid generation")
    if cadence not in ("standard", "guarded"):
        raise ValueError("invalid probe cadence")
    signal.signal(signal.SIGTERM, terminate)
    fd = sys.stdout.fileno()
    os.set_blocking(fd, False)
    sequence = 0
    try:
        with (ThreadPoolExecutor(max_workers=1) if cadence == "guarded" else nullcontext()) as pool:
            while True:
                pending_denial = None
                for probe in PROBES:
                    if pool is not None and probe == PROBES[2]:
                        pending_denial = pool.submit(sample, PROBES[-1])
                    if pending_denial is not None and probe == PROBES[-1]:
                        started, result, completed = pending_denial.result()
                    else:
                        started, result, completed = sample(probe)
                    sequence += 1
                    frame = encode(probe, result, sequence, lab_generation, worker_generation,
                                   started=started, completed=completed)
                    if os.write(fd, frame) != len(frame):
                        return 2
                time.sleep(ROUND_PAUSE if cadence == "standard" else 0.1)
    except BlockingIOError:
        return PIPE_BACKPRESSURE_EXIT
    except OSError:
        # A stalled or closed collector invalidates this worker stream.
        return 2


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
