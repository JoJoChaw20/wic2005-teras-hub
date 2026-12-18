"""Mode switches and admission based on consecutive probe observations."""

import json
import math
from dataclasses import dataclass

from .detector import fresh
from .models import Modes, TcpObservation


@dataclass(frozen=True)
class Settings:
    failed_checks: int = 3
    check_interval: float = 2
    cooldown: float = 60
    max_attempts: int = 2
    attempt_window: float = 600
    max_sample_age: float = 15
    operation_timeout: float = 20

    def __post_init__(self):
        for key, value in vars(self).items():
            if type(value) not in (int, float) or not 0 < value <= 86400 or not math.isfinite(value):
                raise ValueError(f"{key} must be positive and at most 86400")
        if type(self.failed_checks) is not int or type(self.max_attempts) is not int:
            raise ValueError("failed_checks and max_attempts must be integers")
        if self.failed_checks < 3 or self.check_interval < 2:
            raise ValueError("recovery requires at least three observations at least two seconds apart")


def load_settings(path):
    return Settings(**json.loads(path.read_text(encoding="utf-8")))


def read_modes(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if (type(data) is not dict or data.keys() != {"maintenance", "experiment"}
            or any(type(value) is not bool for value in data.values())):
        raise ValueError("mode switches must contain Boolean maintenance and experiment fields")
    return Modes(**data)


def mode_issue(modes):
    if (type(modes) is not Modes or type(modes.maintenance) is not bool
            or type(modes.experiment) is not bool):
        return "mode_switches_unavailable"
    if modes.maintenance:
        return "maintenance"
    if modes.experiment:
        return "experiment"
    return None


def attempt_issue(now, latest, count, settings):
    if latest is not None and now - latest < settings.cooldown:
        return "cooldown"
    if count >= settings.max_attempts:
        return "attempt_limit"
    return None


def failure_tail(data, now, settings):
    history = data.tcp_history
    if type(history) is not tuple or not history:
        raise ValueError("monitoring_history_unavailable")
    previous = None
    for sample in history:
        if (type(sample) is not TcpObservation or type(sample.sequence) is not int or sample.sequence < 1
                or type(sample.at) not in (float, int) or not 0 < sample.at <= now
                or type(sample.status) is not int or sample.status not in (-1, 0, 1)
                or previous is not None and (sample.sequence != previous.sequence + 1 or sample.at <= previous.at)):
            raise ValueError("monitoring_history_invalid")
        previous = sample
    if (previous.at, previous.status) != (data.tcp_at, data.tcp_up):
        raise ValueError("monitoring_history_invalid")

    tail = []
    later = None
    for sample in reversed(history):
        if (sample.status != 0 or not fresh(sample.at, now, settings.max_sample_age)
                or later is not None and later.at - sample.at < settings.check_interval):
            break
        tail.append(sample)
        later = sample
    return tuple(reversed(tail))


class FailureStreak:
    def __init__(self):
        self.last_seen = None
        self.reset()

    def reset(self):
        self.last_poll = None
        self.counted = ()
        self.revision = None

    def observe(self, tail, latest, revision, now, settings):
        if self.last_seen is not None and latest != self.last_seen and (
            latest.sequence <= self.last_seen.sequence or latest.at <= self.last_seen.at
        ):
            raise ValueError("monitoring_history_invalid")
        self.last_seen = latest
        if (not tail or self.last_poll is not None and now - self.last_poll > 2 * settings.check_interval
                or self.revision != revision
                or self.counted and self.counted[-1] not in tail):
            self.reset()
        if self.last_poll is not None and now - self.last_poll < settings.check_interval:
            return False
        self.last_poll = now
        self.revision = revision
        self.counted = tuple(sample for sample in self.counted if sample in tail)
        if tail and (not self.counted or self.counted[-1] != tail[-1]):
            self.counted += (tail[-1],)
        return len(self.counted) >= settings.failed_checks
