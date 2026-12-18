"""Poll Teras Hub targets and expose the latest observations to Prometheus."""

import argparse
import errno
import ipaddress
import json
import logging
import math
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import yaml
from prometheus_client import CollectorRegistry, start_http_server
from prometheus_client.core import GaugeMetricFamily


LOGGER = logging.getLogger(__name__)
PING_COUNTS = re.compile(r"(\d+) packets? transmitted, (\d+)(?: packets?)? received")
PING_RTT = re.compile(r"^rtt [^=]+= [\d.]+/([\d.]+)/", re.MULTILINE)
TCP_FAILURES = {errno.ECONNREFUSED, errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ETIMEDOUT}
CONFIG_KEYS = {"environment", "source", "interval_seconds", "stale_after_seconds",
               "timeout_seconds", "ping_count", "targets"}
TARGET_KEYS = {"name", "tenant", "address", "tcp_port"}
HOST_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


@dataclass(frozen=True)
class Target:
    name: str
    tenant: str
    address: str
    tcp_port: int | None


@dataclass(frozen=True)
class Config:
    environment: str
    source: str
    interval_seconds: float
    stale_after_seconds: float
    timeout_seconds: float
    ping_count: int
    targets: tuple[Target, ...]


@dataclass(frozen=True)
class IcmpResult:
    reachable: int = -1
    loss_ratio: float = math.nan
    rtt_milliseconds: float = math.nan


@dataclass(frozen=True)
class Observation[Result]:
    result: Result
    completed_at: float
    completed_monotonic: float


def reject_unknown_keys(mapping: dict, allowed: set[str], context: str) -> None:
    for key in mapping:
        if key not in allowed:
            raise ValueError(f"{context}: unknown key {key!r}")


def valid_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        host = address.removesuffix(".")
        return (
            len(host) <= 253
            and not re.fullmatch(r"[0-9.]+", host)
            and all(HOST_LABEL.fullmatch(part) for part in host.split("."))
        )
    scope = getattr(ip, "scope_id", None)
    return scope is None or re.fullmatch(r"[a-zA-Z0-9_.-]+", scope) is not None


def load_config(path: Path) -> Config:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("configuration must be a mapping")
    reject_unknown_keys(data, CONFIG_KEYS, "configuration")

    def label(mapping, key, context="configuration"):
        value = mapping.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{context}: {key} must be a non-empty string")
        return value.strip()

    def seconds(key):
        value = data.get(key)
        if type(value) not in (int, float) or not 0 < value <= threading.TIMEOUT_MAX:
            raise ValueError(f"{key} must be a positive number up to {threading.TIMEOUT_MAX:g} seconds")
        return float(value)

    environment = label(data, "environment")
    if environment not in {"simulated", "live"}:
        raise ValueError("environment must be simulated or live")
    source = label(data, "source")
    interval = seconds("interval_seconds")
    stale_after = seconds("stale_after_seconds")
    timeout = seconds("timeout_seconds")
    if stale_after <= interval:
        raise ValueError("stale_after_seconds must exceed interval_seconds")
    ping_count = data.get("ping_count")
    if type(ping_count) is not int or not 1 <= ping_count <= 10:
        raise ValueError("ping_count must be an integer from 1 to 10")

    entries = data.get("targets")
    if not isinstance(entries, list) or not entries:
        raise ValueError("targets must be a non-empty list")
    targets = []
    names = set()
    for index, entry in enumerate(entries, start=1):
        context = f"target {index}"
        if not isinstance(entry, dict):
            raise ValueError(f"{context} must be a mapping")
        reject_unknown_keys(entry, TARGET_KEYS, context)
        name = label(entry, "name", context)
        if name in names:
            raise ValueError(f"duplicate target name: {name}")
        address = label(entry, "address", name)
        if not valid_address(address):
            raise ValueError(f"{name}: invalid IP address or hostname {address!r}")
        port = entry.get("tcp_port")
        if "tcp_port" in entry and (type(port) is not int or not 1 <= port <= 65535):
            raise ValueError(f"{name}: tcp_port must be an integer from 1 to 65535")
        targets.append(Target(name, label(entry, "tenant", name), address, port))
        names.add(name)

    return Config(environment, source, interval, stale_after, timeout, ping_count, tuple(targets))


def probe_icmp(address: str, count: int, timeout: float) -> IcmpResult:
    # iputils sends one request per second by default. Allow time for all sends
    # and the final reply, including a small margin for process startup.
    try:
        result = subprocess.run(
            ["ping", "-n", "-q", "-c", str(count), "-W", str(timeout), "--", address],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "LC_ALL": "C"},
            timeout=count + timeout + 1,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        LOGGER.warning("ICMP probe unavailable for %s: %s", address, error)
        return IcmpResult()

    counts = PING_COUNTS.search(result.stdout)
    if result.returncode in (0, 1) and counts:
        transmitted, received = map(int, counts.groups())
        if transmitted == count and 0 <= received <= transmitted:
            avg = PING_RTT.search(result.stdout)
            return IcmpResult(
                int(received > 0),
                (transmitted - received) / transmitted,
                float(avg[1]) if received and avg else math.nan,
            )

    LOGGER.warning("No complete ICMP result for %s (exit %s): %s",
                   address, result.returncode, result.stderr.strip())
    return IcmpResult()


def resolve_tcp_addresses(address: str, port: int, deadline: float):
    try:
        return socket.getaddrinfo(address, port, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)
    except socket.gaierror:
        # getaddrinfo has no per-call deadline. Isolate DNS so the resolver is
        # stopped and reaped if it exceeds the remaining probe budget.
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("address resolution deadline expired")
        resolver = (
            "import json, socket, sys; "
            "print(json.dumps(socket.getaddrinfo(sys.argv[1], int(sys.argv[2]), type=socket.SOCK_STREAM)))"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", resolver, address, str(port)],
            capture_output=True, text=True, timeout=remaining, check=False,
        )
        if result.returncode:
            raise OSError("hostname resolution failed")
        return json.loads(result.stdout)


def probe_tcp(address: str, port: int, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    try:
        candidates = resolve_tcp_addresses(address, port, deadline)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        LOGGER.warning("TCP address resolution unavailable for %s port %d: %s", address, port, error)
        return -1

    # Unknown until at least one connection attempt gives a definite result.
    status = -1
    probe_error = False
    for family, kind, protocol, _, destination in candidates:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            with socket.socket(family, kind, protocol) as connection:
                connection.settimeout(remaining)
                connection.connect(tuple(destination))
                return 1
        except (TimeoutError, ConnectionRefusedError):
            status = 0
        except OSError as error:
            if error.errno in TCP_FAILURES:
                status = 0
            else:
                probe_error = True
                LOGGER.warning("TCP probe unavailable for %s port %d: %s", address, port, error)
    return -1 if probe_error else status


class Monitor:
    def __init__(self, config: Config):
        self.config = config
        self.icmp_observations: dict[str, Observation[IcmpResult]] = {}
        self.tcp_observations: dict[str, Observation[int]] = {}
        self.lock = threading.Lock()
        self.stop = threading.Event()

    def poll_icmp(self, target: Target) -> None:
        result = probe_icmp(target.address, self.config.ping_count, self.config.timeout_seconds)
        completed = Observation(result, time.time(), time.monotonic())
        with self.lock:
            self.icmp_observations[target.name] = completed

    def poll_tcp(self, target: Target) -> None:
        if target.tcp_port is None:
            return
        result = probe_tcp(target.address, target.tcp_port, self.config.timeout_seconds)
        completed = Observation(result, time.time(), time.monotonic())
        with self.lock:
            self.tcp_observations[target.name] = completed

    def run_probe(self, target: Target, poll) -> None:
        while not self.stop.is_set():
            started = time.monotonic()
            poll(target)
            self.stop.wait(max(0, self.config.interval_seconds - (time.monotonic() - started)))

    def collect(self):
        labels = ["environment", "source", "tenant", "target", "address"]
        rtt = GaugeMetricFamily("teras_probe_rtt_milliseconds", "Mean ICMP reply RTT in milliseconds.", labels=labels)
        loss = GaugeMetricFamily("teras_probe_packet_loss_ratio", "Fraction of ICMP requests without replies.", labels=labels)
        link = GaugeMetricFamily("teras_probe_link_up", "ICMP state: 1 reachable, 0 down, -1 unknown.", labels=labels)
        tcp = GaugeMetricFamily("teras_probe_tcp_up", "TCP state: 1 reachable, 0 down, -1 unknown.", labels=[*labels, "port"])
        timestamp = GaugeMetricFamily(
            "teras_probe_completed_timestamp_seconds",
            "Unix time of the older required probe result, or NaN if a required probe has yet to complete.",
            labels=labels,
        )
        stale = GaugeMetricFamily(
            "teras_probe_stale", "1 when any required probe is stale or has yet to complete.", labels=labels,
        )
        result_timestamp = GaugeMetricFamily(
            "teras_probe_result_timestamp_seconds", "Unix time of the last result for this probe.",
            labels=[*labels, "probe"],
        )
        result_stale = GaugeMetricFamily(
            "teras_probe_result_stale", "1 when this probe is stale or has yet to complete.",
            labels=[*labels, "probe"],
        )

        with self.lock:
            icmp_snapshot = self.icmp_observations.copy()
            tcp_snapshot = self.tcp_observations.copy()
        now = time.monotonic()

        def fresh(observation):
            return observation is not None and now - observation.completed_monotonic < self.config.stale_after_seconds

        for target in self.config.targets:
            values = [self.config.environment, self.config.source, target.tenant, target.name, target.address]
            last_icmp = icmp_snapshot.get(target.name)
            icmp = last_icmp.result if fresh(last_icmp) else IcmpResult()
            rtt.add_metric(values, icmp.rtt_milliseconds)
            loss.add_metric(values, icmp.loss_ratio)
            link.add_metric(values, icmp.reachable)

            results = {"icmp": last_icmp}
            if target.tcp_port is not None:
                last_tcp = tcp_snapshot.get(target.name)
                results["tcp"] = last_tcp
                tcp.add_metric([*values, str(target.tcp_port)], last_tcp.result if fresh(last_tcp) else -1)

            for probe, observation in results.items():
                result_timestamp.add_metric([*values, probe], observation.completed_at if observation else math.nan)
                result_stale.add_metric([*values, probe], int(not fresh(observation)))
            stale.add_metric(values, int(not all(map(fresh, results.values()))))
            if all(results.values()):
                oldest = min(results.values(), key=lambda result: result.completed_monotonic)
                timestamp.add_metric(values, oldest.completed_at)
            else:
                timestamp.add_metric(values, math.nan)
        yield from (rtt, loss, link, tcp, timestamp, stale, result_timestamp, result_stale)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--config", type=Path)
    mode.add_argument("--live-directory", type=Path)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9108)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = None
    if args.live_directory is None:
        try:
            config = load_config(args.config)
        except (OSError, ValueError, yaml.YAMLError) as error:
            parser.error(f"{args.config}: {error}")
        monitor = Monitor(config)
        stop = monitor.stop
    else:
        from monitoring.exporter.live import LiveCollector
        monitor = LiveCollector(args.live_directory)
        stop = threading.Event()
    registry = CollectorRegistry()
    registry.register(monitor)
    try:
        server, _ = start_http_server(args.port, addr=args.bind, registry=registry)
    except (OSError, OverflowError) as error:
        parser.error(str(error))
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal_number, lambda *_: stop.set())
    for target in config.targets if config is not None else ():
        threading.Thread(target=monitor.run_probe, args=(target, monitor.poll_icmp), daemon=True).start()
        if target.tcp_port is not None:
            threading.Thread(target=monitor.run_probe, args=(target, monitor.poll_tcp), daemon=True).start()

    LOGGER.info("Exporter listening on %s port %s (%s, source %s)",
                args.bind, server.server_port, config.environment if config else "live",
                config.source if config else "a1")
    stop.wait()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main()
