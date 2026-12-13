"""Read Phase 1 observations from Prometheus or a labelled simulation."""

import ipaddress
import json
import time
from collections import deque
from typing import Protocol
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from .models import MonitoringState, ProbeIdentity, TcpObservation


class MonitoringReader(Protocol):
    environment: str
    identity: ProbeIdentity

    def read(self, deadline: float) -> MonitoringState: ...


class PrometheusMonitoring:
    def __init__(self, url, instance, address, *, environment="live", source="a1",
                 tenant="startup", target="a2", monotonic=time.monotonic, wall=time.time):
        parsed = urlsplit(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("expected a Prometheus base URL without credentials")
        if environment == "live":
            ipaddress.IPv4Address(address)
            if (source, tenant, target) != ("a1", "startup", "a2"):
                raise ValueError("live monitoring must identify the A1 to A2 path")
        elif environment != "simulated":
            raise ValueError("invalid monitoring environment")
        self.url = url.rstrip("/")
        self.environment = environment
        self.identity = ProbeIdentity(environment, source, tenant, target, address)
        self.wall = wall
        self.monotonic = monotonic
        self.scrape_labels = {"job": "teras-monitoring", "instance": instance}
        self.target_labels = {**self.scrape_labels, "environment": environment, "source": source,
                              "tenant": tenant, "target": target, "address": address}
        self.metrics = {
            ("up", ""): self.scrape_labels,
            ("c5_scrape_timestamp", ""): self.scrape_labels,
            ("teras_probe_link_up", ""): self.target_labels,
            ("teras_probe_tcp_up", ""): {**self.target_labels, "port": "8080"},
        }
        for probe in ("icmp", "tcp"):
            for metric in ("teras_probe_result_timestamp_seconds", "teras_probe_result_stale"):
                self.metrics[(metric, probe)] = {**self.target_labels, "probe": probe}

    def read(self, deadline):
        terms = []
        for (name, _), labels in self.metrics.items():
            selector = "{" + ",".join(f"{key}={json.dumps(value, ensure_ascii=False)}"
                                      for key, value in labels.items()) + "}"
            if name == "c5_scrape_timestamp":
                terms.append(f'label_replace(timestamp(up{selector}), "__name__", "{name}", "job", ".+")')
            else:
                terms.append(name + selector)
        remaining = deadline - self.monotonic()
        if remaining <= 0:
            raise TimeoutError
        params = urlencode({"query": " or on (__name__, probe) ".join(terms), "time": self.wall(),
                            "timeout": f"{remaining:.6f}"})
        with urlopen(f"{self.url}/api/v1/query?{params}", timeout=remaining) as response:
            payload = json.loads(response.read(65537))
        if self.monotonic() >= deadline:
            raise TimeoutError
        if payload["status"] != "success" or payload["data"]["resultType"] != "vector":
            raise ValueError("invalid Prometheus result")

        values = {}
        for row in payload["data"]["result"]:
            labels = row["metric"]
            key = (labels.get("__name__", ""), labels.get("probe", ""))
            expected = self.metrics.get(key)
            if expected is None or key in values or any(labels.get(k) != v for k, v in expected.items()):
                raise ValueError("unexpected or duplicate Prometheus series")
            values[key] = float(row["value"][1])
        if values.keys() != self.metrics.keys():
            raise ValueError("missing monitoring series")

        def state(name, probe=""):
            value = values[(name, probe)]
            if value not in (-1, 0, 1):
                raise ValueError("invalid monitoring state")
            return int(value)

        return MonitoringState(
            self.environment, state("up") == 1, values[("c5_scrape_timestamp", "")],
            state("teras_probe_link_up"), state("teras_probe_result_stale", "icmp") != 0,
            values[("teras_probe_result_timestamp_seconds", "icmp")],
            state("teras_probe_tcp_up"), state("teras_probe_result_stale", "tcp") != 0,
            values[("teras_probe_result_timestamp_seconds", "tcp")],
            self.identity,
        )


class SimulatedMonitoring:
    environment = "simulated"
    identity = ProbeIdentity("simulated", "a1", "startup", "a2", "simulated-a2")

    def __init__(self, wall, advance):
        self.wall = wall
        self.advance = advance
        self.tcp_up = 0
        self.history = deque(maxlen=512)
        self.sequence = 0

    def record(self):
        self.sequence += 1
        self.history.append(TcpObservation(self.sequence, self.wall(), self.tcp_up))

    def read(self, deadline):
        now = self.wall()
        if not self.history or self.history[-1].at != now:
            self.record()
        last = self.history[-1]
        return MonitoringState(self.environment, True, now, 1, False, now, last.status, False, last.at,
                               self.identity, tuple(self.history))

    def recovered(self):
        self.tcp_up = 1
        return self.read(None)
