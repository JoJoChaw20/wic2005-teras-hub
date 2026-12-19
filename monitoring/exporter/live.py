"""Prometheus collection of trusted C4 observations, without tenant sockets."""

import math
import time

from prometheus_client.core import GaugeMetricFamily

from monitoring.live_history import (
    HISTORY_CAPACITY, SCHEMA_VERSION, SNAPSHOT_FIELDS, HistoryError, HistoryUnavailable,
    load_snapshot, validate_history,
)
from monitoring.live_probe import GENERATION, PROBES
from monitoring.live_share import READER_GID, SESSION_FILE, STATUS_FILE


UNKNOWN = -1
LABELS = ["environment", "source", "tenant", "target", "address", "family"]
STREAM_ERRORS = {"invalid_observation", "pipe_backpressure", "truncated_observation"}


class LiveCollector:
    def __init__(self, directory):
        self.directory = directory

    def session(self):
        session = load_snapshot(self.directory / SESSION_FILE, shared_gid=READER_GID, max_bytes=512)
        if (type(session) is not dict or session.keys() != {"lab_generation", "worker_generation"}
                or not all(type(value) is str and GENERATION.fullmatch(value) for value in session.values())):
            raise HistoryError("invalid monitor session")
        return session

    def read(self):
        """Return history, history validity, worker state, listener state."""
        try:
            session = self.session()
            report = load_snapshot(self.directory / STATUS_FILE, shared_gid=READER_GID)
            if session != self.session():
                raise HistoryUnavailable("monitor session changed during scrape")
            if (type(report) is not dict or report.keys() != SNAPSHOT_FIELDS
                    or type(report["schema_version"]) is not int or report["schema_version"] != SCHEMA_VERSION):
                raise HistoryError("invalid monitor snapshot schema")
            if any(report[key] != value for key, value in session.items()):
                raise HistoryUnavailable("monitor generation changed")
            if report["status"] == "starting":
                raise HistoryUnavailable("monitor is starting")
            if report["status"] in ("failed", "stopped"):
                codes = report["listener_returncodes"]
                if (type(report["history"]) is not dict or report["history"].get("valid") is not False
                        or report["history"].get("entries") != [] or report["observations"] != []
                        or report["expires_monotonic_ns"] is not None
                        or type(codes) is not list or len(codes) != 8
                        or any(code is not None and type(code) is not int for code in codes)
                        or report["worker_returncode"] is not None and type(report["worker_returncode"]) is not int
                        or report["reason"] is not None and type(report["reason"]) is not str):
                    raise HistoryError("invalid terminal monitor snapshot")
                worker = 0 if report["worker_returncode"] is not None else UNKNOWN
                listeners = 0 if any(code is not None for code in codes) else UNKNOWN
                validity = 0 if report["reason"] in STREAM_ERRORS else UNKNOWN
                return None, validity, worker, listeners
            history = validate_history(report, **session)
        except HistoryUnavailable:
            return None, UNKNOWN, UNKNOWN, UNKNOWN
        except HistoryError:
            return None, 0, UNKNOWN, UNKNOWN
        return history, 1, 1, 1

    def collect(self):
        history, validity, worker, listeners = self.read()
        now = time.monotonic_ns()
        if history is not None and now >= history.expires_monotonic_ns:
            history, validity, worker, listeners = None, UNKNOWN, UNKNOWN, UNKNOWN
        for name, help_text, value in (
            ("teras_live_mode", "1 for the C4 snapshot exporter.", 1),
            ("teras_live_collector_up", "1 when a fresh coherent collector snapshot is available.", int(history is not None)),
            ("teras_live_worker_up", "1 in a validated running snapshot, 0 exited, -1 unknown.", worker),
            ("teras_live_listeners_up", "1 in a validated running snapshot, 0 an owned listener exited, -1 unknown.", listeners),
            ("teras_live_history_valid", "1 contiguous, 0 invalid, -1 unavailable.", validity),
            ("teras_live_history_size", "Retained validated observations.", len(history.entries) if history else math.nan),
            ("teras_live_history_capacity", "Maximum retained observations.", HISTORY_CAPACITY),
            ("teras_live_history_evicted", "Normally evicted observations in this generation.", history.evicted_through_sequence if history else math.nan),
        ):
            metric = GaugeMetricFamily(name, help_text, labels=["environment"])
            metric.add_metric(["live"], value)
            yield metric

        link = GaugeMetricFamily("teras_probe_link_up", "ICMP state: 1 reachable, 0 down, -1 unknown.", labels=LABELS)
        rtt = GaugeMetricFamily("teras_probe_rtt_milliseconds", "ICMP echo RTT in milliseconds.", labels=LABELS)
        tcp = GaugeMetricFamily("teras_probe_tcp_up", "TCP handshake: 1 connected, 0 failed, -1 unknown.", labels=[*LABELS, "port"])
        service = GaugeMetricFamily("teras_live_service_up", "TCP 8080 application: 1 verified, 0 failed, -1 unknown or wrong identity.",
                                    labels=[*LABELS, "port"])
        policy = GaugeMetricFamily("teras_live_policy_denial", "TCP 8081: 1 pre-handshake timeout, 0 connected, -1 inconclusive.",
                                   labels=[*LABELS, "port"])
        identity = GaugeMetricFamily("teras_live_endpoint_identity", "1 verified A2, 0 mismatch, -1 unknown.",
                                     labels=[*LABELS, "port"])
        age = GaugeMetricFamily("teras_live_observation_age_seconds", "Monotonic age of the latest valid observation.",
                                labels=[*LABELS, "probe", "port"])
        timestamp = GaugeMetricFamily("teras_probe_result_timestamp_seconds", "Unix completion timestamp.",
                                      labels=[*LABELS, "probe", "port"])
        stale = GaugeMetricFamily("teras_probe_result_stale", "1 when a fresh validated observation is unavailable.",
                                  labels=[*LABELS, "probe", "port"])
        rows = {entry["probe"]: entry for entry in history.observations} if history else {}
        for probe in PROBES:
            fixed = probe.labels()
            row = rows.get(fixed["probe"])
            outcome = row["outcome"] if row else "unknown"
            labels = ["live", fixed["source"], fixed["tenant"], fixed["destination"], fixed["address"], f"ipv{probe.family}"]
            port = str(probe.port) if probe.port is not None else ""
            result_labels = [*labels, "icmp" if probe.port is None else "tcp", port]
            age.add_metric(result_labels, (now - row["completed_monotonic_ns"]) / 1e9 if row else math.nan)
            timestamp.add_metric(result_labels, row["completed_unix_ns"] / 1e9 if row else math.nan)
            stale.add_metric(result_labels, int(row is None))
            if probe.port is None:
                link.add_metric(labels, {"success": 1, "failed": 0, "timeout": 0}.get(outcome, UNKNOWN))
                rtt.add_metric(labels, row["rtt_ms"] if outcome == "success" else math.nan)
                continue

            connected = row["connected"] if row else False
            failure = outcome in ("failed", "timeout")
            tcp.add_metric([*labels, port], 1 if connected else 0 if failure else UNKNOWN)
            identity.add_metric([*labels, port], {"success": 1, "unexpected_identity": 0}.get(outcome, UNKNOWN))
            if probe.port == 8080:
                service.add_metric([*labels, port], 1 if outcome == "success" else
                                   0 if failure or outcome == "invalid" else UNKNOWN)
            else:
                policy.add_metric([*labels, port], 0 if connected else 1 if outcome == "timeout" else UNKNOWN)
        yield from (link, rtt, tcp, service, policy, identity, age, timestamp, stale)
