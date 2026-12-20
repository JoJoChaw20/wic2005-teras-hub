"""Explicit read-only evaluation of the C4 lab using genuine probe history."""

import argparse
import http.client
import json
import re
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from automation.c4.auth import read_token_file
from monitoring.live_history import (
    RECOVERY_PROBE, HistoryError, HistoryUnavailable, load_snapshot, tcp_observation, validate_history,
)
from monitoring.live_probe import ADDRESSES, GENERATION, PROBES
from monitoring.live_share import READER_GID
from recovery.detector import Detector, monitoring_issue
from recovery.models import MonitoringState, Policy, ProbeIdentity
from recovery.safeguards import failure_tail, load_settings
from security.service import ConfigurationError, TokenAuth, unique_fields


ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ProbeIdentity("live", "a1", "startup", "a2", ADDRESSES[4])
PROBE_NAMES = tuple(probe.labels()["probe"] for probe in PROBES)
HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
SAFETY_REASONS = {"maintenance", "experiment", "manual_change", "halted", "recovery_halted",
                  "journal_unavailable", "mode_unavailable", "safety_state_unavailable", "cooldown", "attempt_limit"}


class StateUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class Readback:
    lab: str
    worker: str
    intent: str
    observed: str
    scope: str
    write: int
    start: int
    end: int
    safety: str | None

    @property
    def revision(self):
        return self.lab, self.worker, self.intent, self.observed, self.scope, self.write

    @classmethod
    def parse(cls, data, now, max_age_ns, *, guarded=False):
        try:
            window = data["readback"]
            lab, worker = data["lab_generation"], window["worker_generation"]
            intent, observed = data["intent_fingerprint"], data["observed_fingerprint"]
            write, start, end = (window[key] for key in ("last_write_monotonic_ns",
                                "started_monotonic_ns", "completed_monotonic_ns"))
            scope, safety = data["scope"], data["observation_safety"]
            if (not all(GENERATION.fullmatch(value) for value in (lab, worker))
                    or not all(HEX_DIGEST.fullmatch(value) for value in (intent, observed))
                    or any(type(value) is not int for value in (write, start, end))
                    or not 0 < write <= start <= end <= now or now - start >= max_age_ns
                    or scope not in ("in_sync", "exact_missing_rule_10", "outside_scope")
                    or safety is not None and safety not in SAFETY_REASONS
                    or type(data["admission_enabled"]) is not bool
                    or not guarded and data["admission_enabled"] is not False):
                raise ValueError
            return cls(lab, worker, intent, observed, scope, write, start, end, safety)
        except (KeyError, TypeError, ValueError) as error:
            raise StateUnavailable("c4_state_unverifiable") from error


class ReadOnlyC4:
    """The only HTTP operation available to the observer."""

    def __init__(self, token, port, *, timeout=3):
        TokenAuth(token)
        if not 1 <= port <= 65535:
            raise ValueError("invalid C4 port")
        self._token, self.port = token, port
        self.timeout = timeout

    def read(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            conn.request("GET", "/recovery/state", headers={"Authorization": "Bearer " + self._token})
            response = conn.getresponse()
            if response.status in (401, 403):
                raise StateUnavailable("c4_authentication_or_authorization_failed")
            if response.status != 200:
                raise StateUnavailable("c4_state_unavailable")
            raw = response.read(65537)
            if len(raw) > 65536:
                raise StateUnavailable("c4_state_unverifiable")
            return json.loads(raw, object_pairs_hook=unique_fields)
        except StateUnavailable:
            raise
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise StateUnavailable("c4_state_unavailable") from None
        finally:
            conn.close()


class ObservationHistory:
    """Keep only fresh rows bracketed by matching independent readbacks."""

    def __init__(self, settings):
        self.max_age_ns = int(settings.max_sample_age * 1e9)
        self.reset()

    def reset(self):
        self.anchors = []
        self.cursor = None
        self.rows = {}

    def update(self, report, current, now):
        previous = self.anchors[-1] if self.anchors else None
        cursor = self.cursor
        if previous is None or previous.revision != current.revision or previous.safety or current.safety:
            self.rows.clear()
            self.anchors.clear()
            cursor = None
        if report.get("status") in ("starting", "failed", "stopped"):
            raise HistoryUnavailable("monitoring_infrastructure_unavailable")
        generations = report.get("lab_generation"), report.get("worker_generation")
        if (all(type(value) is str and GENERATION.fullmatch(value) for value in generations)
                and generations != (current.lab, current.worker)):
            raise HistoryError("generation_mismatch")
        history = validate_history(report, lab_generation=current.lab, worker_generation=current.worker,
                                   after_sequence=cursor)
        self.cursor = history.last_sequence
        self.anchors = [anchor for anchor in self.anchors if now - anchor.end < self.max_age_ns]
        lower = self.anchors[0].end if self.anchors else current.end
        self.anchors.append(current)
        if previous is None:
            return "awaiting_readback_bracket", history, {}
        if previous.revision != current.revision:
            return "revision_or_generation_changed", history, {}
        if previous.safety or current.safety:
            return current.safety or "awaiting_readback_bracket", history, {}
        if not previous.end < current.start or now - previous.end >= self.max_age_ns:
            self.rows.clear()
            self.anchors = [current]
            return "readback_interval_unverifiable", history, {}
        retained = {row["sequence"] for row in history.entries}
        self.rows = {seq: row for seq, row in self.rows.items()
                     if seq in retained and now - row["completed_monotonic_ns"] < self.max_age_ns}
        for row in history.entries:
            if lower < row["started_monotonic_ns"] and row["completed_monotonic_ns"] < current.start:
                self.rows[row["sequence"]] = row
        return None, history, self.rows


class Observer:
    def __init__(self, settings, baseline, read_state, read_history, *, verification=None, guarded=False):
        self.settings, self.read_state, self.read_history = settings, read_state, read_history
        self.detector = Detector(baseline, "live", settings.max_sample_age)
        self.history = ObservationHistory(settings)
        # An independent pre-operation evidence provider is exercised by controlled fixtures.
        # The live CLI has no provider for a same-revision positive control or tenant-isolation proof.
        self.verification = verification
        self.guarded = guarded

    def decide(self):
        current = None
        try:
            raw = self.read_state()
            current = Readback.parse(raw, time.monotonic_ns(), self.history.max_age_ns, guarded=self.guarded)
            if current.safety:
                self.history.reset()
                return self.record(current.safety, current)
            if self.guarded and not raw["admission_enabled"]:
                self.history.reset()
                return self.record("recovery_disabled", current)
            if self.guarded:
                monitoring = raw.get("monitoring")
                research = monitoring.get("research") if type(monitoring) is dict else None
                if (type(research) is not dict or research.get("status") != "fresh"
                        or research.get("health") != "up"):
                    self.history.reset()
                    return self.record("research_service_not_healthy", current)
            report = self.read_history()
            if type(report) is not dict:
                raise HistoryError("invalid_history")
            issue, history, rows = self.history.update(report, current, time.monotonic_ns())
        except StateUnavailable as error:
            self.history.reset()
            return self.record(str(error), current)
        except HistoryUnavailable as error:
            self.history.reset()
            reason = "monitoring_stale" if str(error) == "monitor snapshot expired" else "monitoring_unavailable"
            return self.record(reason, current)
        except (HistoryError, OSError, KeyError, IndexError, TypeError) as error:
            self.history.reset()
            return self.record("generation_mismatch" if str(error) == "generation_mismatch"
                               else "invalid_history", current)
        return self.evaluate(current, issue, history, rows)

    def evaluate(self, current, issue, history, rows):
        def record(reason, count=0, latest=None):
            result = self.record(reason, current, history.last_sequence, count, latest)
            result["attested_through_sequence"] = max(rows, default=None)
            return result

        if current.scope == "outside_scope":
            return record("ineligible_network_drift")
        if issue:
            return record(issue)
        for row in history.observations:
            if row["outcome"] in ("unexpected_identity", "infrastructure_failure", "unknown", "invalid"):
                return record({"unexpected_identity": "endpoint_identity_mismatch",
                               "infrastructure_failure": "monitoring_infrastructure_failure"}.get(
                                   row["outcome"], "inconclusive_probe"))
        # An observed policy allowance invalidates any older denial, even if the new row is not attested.
        if any(row["port"] == 8081 and row["connected"] for row in history.observations):
            return record("unexpected_8081_allowance")
        if any(row["outcome"] != "success" for row in history.observations
               if row["port"] is None or (row["family"], row["port"]) == (6, 8080)):
            return record("network_unhealthy")
        if any(row["outcome"] != "timeout" for row in history.observations if row["port"] == 8081):
            return record("port_8081_unverified")
        latest = {row["probe"]: row for row in rows.values()}
        if latest.keys() != set(PROBE_NAMES):
            return record("awaiting_attested_observations")
        icmp4, tcp4, deny4, icmp6, tcp6, deny6 = (latest[name] for name in PROBE_NAMES)
        if any(row["outcome"] != "success" for row in (icmp4, icmp6, tcp6)):
            return record("network_unhealthy")
        if any(row["outcome"] != "timeout" or row["connected"] for row in (deny4, deny6)):
            return record("port_8081_unverified")
        newest_tcp = next(row for row in history.observations if row["probe"] == RECOVERY_PROBE)
        if newest_tcp["sequence"] != tcp4["sequence"] and tcp_observation(newest_tcp).status != 1:
            return record("awaiting_attested_observations")
        tail = []
        for row in reversed(history.entries):
            if row["probe"] != RECOVERY_PROBE or row["sequence"] > tcp4["sequence"]:
                continue
            if row["sequence"] not in rows:
                break
            tail.append(tcp_observation(row))
        samples = tuple(reversed(tail))
        last = samples[-1]
        now = time.time()
        data = MonitoringState("live", True, now, 1, False, icmp4["completed_unix_ns"] / 1e9,
                               last.status, False, last.at, IDENTITY, samples)
        if issue := monitoring_issue(data, "live", now, self.settings.max_sample_age, IDENTITY):
            return record(issue, latest=last.sequence)
        if current.scope == "in_sync":
            return record("healthy" if data.tcp_up == 1 else "policy_intact", latest=last.sequence)
        if data.tcp_up == 1:
            return record("service_up", latest=last.sequence)
        try:
            failures = failure_tail(data, now, self.settings)
            count = len(failures)
        except ValueError:
            return record("invalid_history", latest=last.sequence)
        if count < self.settings.failed_checks:
            waiting = record("insufficient_eligible_failures", count, last.sequence)
            waiting["latest_tcp_completed_unix_ns"] = tcp4["completed_unix_ns"]
            return waiting
        state = self.verification(current, latest) if self.verification else None
        if state is None or state.policy != self.detector.expected_missing or state.revision != current.observed:
            candidate = record("verification_evidence_unavailable", count, last.sequence)
            required = failures[-self.settings.failed_checks]
            first = next(row for row in rows.values() if row["probe"] == RECOVERY_PROBE
                         and row["probe_sequence"] == required.sequence)
            candidate.update(first_required_failure_unix_ns=first["completed_unix_ns"],
                             first_required_failure_monotonic_ns=first["completed_monotonic_ns"],
                             threshold_failure_unix_ns=tcp4["completed_unix_ns"])
            return candidate
        decision = self.detector.inspect(data, state, now, IDENTITY, "protected_readback")
        return record("hypothetically_eligible" if decision.changes else decision.reason, count, last.sequence)

    @staticmethod
    def record(reason, state, sequence=None, count=0, probe_sequence=None):
        result = {"timestamp_unix_ns": time.time_ns(), "mode": "observation_only", "reason": reason,
                  "eligible_failures": count, "global_sequence": sequence, "tcp_probe_sequence": probe_sequence,
                  "mutation_submitted": False, "operation_executed": False}
        if state:
            result.update(lab_generation=state.lab, worker_generation=state.worker,
                          intent_fingerprint=state.intent, observed_fingerprint=state.observed,
                          scope=state.scope, readback_completed_monotonic_ns=state.end)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observation-only", action="store_true", required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, default=Path("/monitor/status.json"))
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--polls", type=int, default=0, help="Exit after N polls; zero runs until stopped.")
    args = parser.parse_args()
    if args.polls < 0:
        parser.error("polls must be nonnegative")
    try:
        client = ReadOnlyC4(read_token_file(args.token_file), args.port)
        settings = load_settings(ROOT / "recovery/config/recovery.json")
        baseline = Policy.from_intent(ROOT / "intent/teras-hub.yaml")
    except (ConfigurationError, OSError, ValueError):
        parser.exit(1, "Observation-only startup refused: configuration or credential unavailable\n")
    observer = Observer(settings, baseline, client.read, lambda: load_snapshot(args.snapshot, shared_gid=READER_GID))
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    previous = None
    remaining = args.polls
    while not stop.is_set():
        started = time.monotonic()
        record = observer.decide()
        key = tuple(record.get(field) for field in ("reason", "lab_generation", "worker_generation",
                    "observed_fingerprint", "intent_fingerprint", "eligible_failures"))
        if key != previous:
            print(json.dumps(record), flush=True)
            previous = key
        if remaining:
            remaining -= 1
            if remaining == 0:
                break
        stop.wait(max(0, settings.check_interval - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
