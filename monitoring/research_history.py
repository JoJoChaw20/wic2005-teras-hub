"""Strict validation and health classification for B1 → B2 HTTP observations."""

import time

from monitoring.live_probe import (
    ADDRESSES, GENERATION, MAX_AGE_NS, PROBE_TIMEOUT, clock_sample, clocks_agree, completion,
)


SCHEMA_VERSION = 1
HISTORY_CAPACITY = 96
RESEARCH_PROBES = tuple(
    {
        "probe": f"b1-b2-v{family}-tcp-8080",
        "source": "b1",
        "tenant": "research",
        "destination": "b2",
        "family": family,
        "address": ADDRESSES[family],
        "port": 8080,
    }
    for family in (4, 6)
)
RESEARCH_OBSERVATION_FIELDS = {
    "probe", "source", "tenant", "destination", "family", "address", "port",
    "outcome", "rtt_ms", "identity", "connected", "sequence", "probe_sequence",
    "lab_generation", "worker_generation", "started_monotonic_ns", "started_unix_ns",
    "completed_monotonic_ns", "completed_unix_ns", "duration_ns",
}
RESEARCH_REPORT_FIELDS = {
    "schema_version", "status", "reason", "lab_generation", "worker_generation",
    "worker_pid", "worker_returncode", "last_sequence", "expires_monotonic_ns", "history",
}
FAILURES = {"failed", "timeout", "invalid", "unexpected_identity"}


class ResearchHistoryError(ValueError):
    """Research evidence is malformed or cannot prove a current observation."""


def validate_observation(record, sequence, lab_generation, worker_generation, previous, now):
    probe = RESEARCH_PROBES[(sequence - 1) % len(RESEARCH_PROBES)]
    expected = {
        **probe,
        "sequence": sequence,
        "probe_sequence": (sequence - 1) // len(RESEARCH_PROBES) + 1,
        "lab_generation": lab_generation,
        "worker_generation": worker_generation,
    }
    if type(record) is not dict or record.keys() != RESEARCH_OBSERVATION_FIELDS:
        raise ResearchHistoryError("invalid research observation fields")
    if any(type(record[key]) is not type(value) or record[key] != value for key, value in expected.items()):
        raise ResearchHistoryError("research observation scope or sequence mismatch")
    started = record["started_monotonic_ns"], record["started_unix_ns"]
    completed = completion(record)
    if any(type(stamp) is not int for stamp in (*started, *completed)):
        raise ResearchHistoryError("invalid research observation timestamps")
    if any(not 0 < start <= end <= current for start, end, current in zip(started, completed, now)):
        raise ResearchHistoryError("research observation timestamp is out of range")
    if previous is not None and any(start < prior or end <= prior
                                    for start, end, prior in zip(started, completed, previous)):
        raise ResearchHistoryError("research observation timestamps are not increasing")
    if type(record["duration_ns"]) is not int or record["duration_ns"] != completed[0] - started[0]:
        raise ResearchHistoryError("invalid research observation duration")
    if not clocks_agree(started, completed) or not clocks_agree(completed, now):
        raise ResearchHistoryError("research observation clocks disagree")
    if previous is not None and not clocks_agree(previous, started):
        raise ResearchHistoryError("research observation clocks disagree between probes")
    outcome = record["outcome"]
    if type(outcome) is not str or outcome not in {
        "success", "failed", "timeout", "unknown", "invalid", "unexpected_identity",
        "infrastructure_failure",
    }:
        raise ResearchHistoryError("invalid research observation outcome")
    if record["rtt_ms"] is not None:
        raise ResearchHistoryError("unexpected research RTT")
    connected, identity = record["connected"], record["identity"]
    if type(connected) is not bool:
        raise ResearchHistoryError("invalid research TCP diagnostic")
    if outcome in {"success", "unexpected_identity", "invalid"} and not connected:
        raise ResearchHistoryError("HTTP evidence without a TCP connection")
    if outcome == "success":
        if identity != "b2" or not connected:
            raise ResearchHistoryError("successful response did not identify B2")
    elif outcome == "unexpected_identity":
        if identity not in (None, "a2") or not connected:
            raise ResearchHistoryError("unexpected research service identity")
    elif identity is not None:
        raise ResearchHistoryError("identity present without a verified HTTP response")
    if record["started_monotonic_ns"] < 0 or record["completed_monotonic_ns"] - started[0] > PROBE_TIMEOUT * 1_000_000_000 + 250_000_000:
        raise ResearchHistoryError("research probe exceeded its bounded duration")


def validate_report(report, *, lab_generation, worker_generation, now_ns=None):
    if not all(type(value) is str and GENERATION.fullmatch(value)
               for value in (lab_generation, worker_generation)):
        raise ResearchHistoryError("research generations are required")
    if type(report) is not dict or report.keys() != RESEARCH_REPORT_FIELDS:
        raise ResearchHistoryError("invalid research report fields")
    if (type(report["schema_version"]) is not int or report["schema_version"] != SCHEMA_VERSION
            or report["lab_generation"] != lab_generation
            or report["worker_generation"] != worker_generation):
        raise ResearchHistoryError("research generation changed")
    status = report["status"]
    if status not in {"starting", "running", "failed", "stopped"}:
        raise ResearchHistoryError("invalid research worker status")
    if type(report["worker_pid"]) is not int or report["worker_pid"] <= 1:
        raise ResearchHistoryError("invalid research worker PID")
    if report["worker_returncode"] is not None and type(report["worker_returncode"]) is not int:
        raise ResearchHistoryError("invalid research worker return code")
    if report["reason"] is not None and type(report["reason"]) is not str:
        raise ResearchHistoryError("invalid research worker reason")
    if type(report["last_sequence"]) is not int or report["last_sequence"] < 0:
        raise ResearchHistoryError("invalid research sequence")
    if type(report["history"]) is not list or len(report["history"]) > HISTORY_CAPACITY:
        raise ResearchHistoryError("invalid research history")
    now = clock_sample() if now_ns is None else (now_ns, time.time_ns())
    entries = report["history"]
    if status in {"failed", "stopped"}:
        if entries or report["expires_monotonic_ns"] is not None:
            raise ResearchHistoryError("terminal research report retained active evidence")
        return (), {}
    if status == "starting":
        if (report["expires_monotonic_ns"] is not None or report["reason"] is not None
                or report["worker_returncode"] is not None):
            raise ResearchHistoryError("starting research report has an expiry")
        if entries:
            first = entries[0]["sequence"]
            if type(first) is not int or first < 1:
                raise ResearchHistoryError("invalid first research sequence")
            previous = None
            for index, entry in enumerate(entries):
                validate_observation(entry, first + index, lab_generation, worker_generation, previous, now)
                previous = completion(entry)
            if report["last_sequence"] != first + len(entries) - 1:
                raise ResearchHistoryError("research history sequence does not reach its head")
        elif report["last_sequence"] != 0:
            raise ResearchHistoryError("research sequence is missing its history")
        return (), {}
    if report["worker_returncode"] is not None or report["reason"] is not None or not entries:
        raise ResearchHistoryError("running research report is incomplete")
    first = entries[0]["sequence"]
    if type(first) is not int or first < 1:
        raise ResearchHistoryError("invalid first research sequence")
    previous = None
    for index, entry in enumerate(entries):
        validate_observation(entry, first + index, lab_generation, worker_generation, previous, now)
        previous = completion(entry)
    if report["last_sequence"] != first + len(entries) - 1:
        raise ResearchHistoryError("research history sequence does not reach its head")
    latest = {entry["probe"]: entry for entry in entries}
    if set(latest) != {probe["probe"] for probe in RESEARCH_PROBES}:
        raise ResearchHistoryError("research history is missing an IP family")
    expiry = min(entry["completed_monotonic_ns"] for entry in latest.values()) + MAX_AGE_NS
    if report["expires_monotonic_ns"] != expiry:
        raise ResearchHistoryError("invalid research freshness expiry")
    return tuple(entries), latest


def observation_state(row, now_ns=None):
    now = time.monotonic_ns() if now_ns is None else now_ns
    if now >= row["completed_monotonic_ns"] + MAX_AGE_NS:
        return "unknown"
    if row["outcome"] == "success" and row["identity"] == "b2" and row["connected"]:
        return "up"
    if row["outcome"] in FAILURES:
        return "down"
    return "unknown"


def service_state(rows, now_ns=None):
    states = [observation_state(rows[probe["probe"]], now_ns) for probe in RESEARCH_PROBES
              if probe["probe"] in rows]
    if any(state == "down" for state in states):
        return "down"
    if len(states) != len(RESEARCH_PROBES) or any(state == "unknown" for state in states):
        return "unknown"
    return "up"
