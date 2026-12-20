"""Continuously probe B1 → B2 HTTP identity independently from startup monitoring."""

import json
import os
import signal
import sys
import time

from monitoring.live_probe import (
    MAX_FRAME, PIPE_BACKPRESSURE_EXIT, Probe, clock_sample, request_identity, unique_fields,
)
from monitoring.research_history import (
    RESEARCH_OBSERVATION_FIELDS, RESEARCH_PROBES, validate_observation,
)


ROUND_PAUSE = 2


def sample(family):
    started = clock_sample()
    result = request_identity(Probe(family, 8080), identity="b2")
    return started, result, clock_sample()


def encode(family, result, sequence, lab_generation, worker_generation, started, completed):
    probe = RESEARCH_PROBES[(sequence - 1) % len(RESEARCH_PROBES)]
    if probe["family"] != family:
        raise ValueError("research probe sequence is out of order")
    record = {
        **probe,
        **vars(result),
        "sequence": sequence,
        "probe_sequence": (sequence - 1) // len(RESEARCH_PROBES) + 1,
        "lab_generation": lab_generation,
        "worker_generation": worker_generation,
        "started_monotonic_ns": started[0],
        "started_unix_ns": started[1],
        "completed_monotonic_ns": completed[0],
        "completed_unix_ns": completed[1],
        "duration_ns": completed[0] - started[0],
    }
    if record.keys() != RESEARCH_OBSERVATION_FIELDS:
        raise ValueError("invalid research observation fields")
    frame = json.dumps(record, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"
    if len(frame) > MAX_FRAME:
        raise ValueError("oversized research observation")
    return frame


def decode(frame, sequence, lab_generation, worker_generation, previous):
    if not 0 < len(frame) < MAX_FRAME:
        raise ValueError("invalid research observation size")
    record = json.loads(frame.decode("ascii"), object_pairs_hook=unique_fields)
    validate_observation(record, sequence, lab_generation, worker_generation, previous, clock_sample())
    return record


def terminate(signum, frame):
    raise SystemExit(0)


def main(lab_generation, worker_generation):
    from monitoring.live_probe import GENERATION

    if not all(GENERATION.fullmatch(value) for value in (lab_generation, worker_generation)):
        raise ValueError("invalid research generation")
    signal.signal(signal.SIGTERM, terminate)
    fd = sys.stdout.fileno()
    os.set_blocking(fd, False)
    sequence = 0
    try:
        while True:
            for family in (4, 6):
                started, result, completed = sample(family)
                sequence += 1
                frame = encode(family, result, sequence, lab_generation,
                               worker_generation, started, completed)
                if os.write(fd, frame) != len(frame):
                    return 2
            time.sleep(ROUND_PAUSE)
    except BlockingIOError:
        return PIPE_BACKPRESSURE_EXIT
    except OSError:
        return 2


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
