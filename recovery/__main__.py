"""Run the standalone C5 simulation or the loopback alert receiver."""

import argparse
import json
import sqlite3
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from .audit import AuditLog, webhook_server
from .c4_adapter import SimulatedC4
from .detector import Detector
from .executor import RecoveryEngine
from .journal import Journal
from .models import NetworkState, Policy, RECOVERY_SCOPE
from .monitoring import SimulatedMonitoring
from .safeguards import load_settings, read_modes


CONFIG = Path(__file__).with_name("config")
INTENT = Path(__file__).resolve().parents[1] / "intent" / "teras-hub.yaml"


class SimulatedClock:
    def __init__(self):
        self.elapsed = 0.0

    def monotonic(self):
        return self.elapsed

    def wall(self):
        return 1_790_000_000 + self.elapsed

    def advance(self, seconds):
        self.elapsed += seconds


def demo(args, directory, journal):
    class VerificationFailure(SimulatedC4):
        def verify(self, operation_id, after, deadline):
            result = super().verify(operation_id, after, deadline)
            return replace(result, state=replace(result.state, port_8081_blocked=False))

    settings = load_settings(args.config)
    clock = SimulatedClock()
    baseline = Policy.from_intent(INTENT)
    detector = Detector(baseline, "simulated", settings.max_sample_age)
    monitoring = SimulatedMonitoring(clock.wall, clock.advance)
    state = NetworkState("simulated", "simulated-initial", "openflow", True, True, True, True,
                         detector.expected_missing)
    adapter_type = VerificationFailure if args.fail_verification else SimulatedC4
    adapter = adapter_type(state, baseline, monitoring, clock.monotonic)
    log = AuditLog(directory, "simulated", clock.wall)
    engine = RecoveryEngine(detector, settings, monitoring, adapter, lambda: read_modes(args.modes),
                            journal, log, clock.wall, clock.monotonic)
    print(f"SIMULATED logs and journal: {directory}")
    startup, pending = engine.startup()
    if startup["active"] or startup["halted"] or pending:
        print(json.dumps({"state": startup, "pending_alerts": pending}))
    for _ in range(settings.failed_checks):
        result = engine.tick()
        print(f"SIMULATED t={clock.monotonic():g}s {result.status}: {result.reason} ({result.operation_id})")
        if result.status != "waiting":
            break
        clock.advance(settings.check_interval)
    return 0 if result.status == "recovered" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo_command = commands.add_parser("demo")
    demo_command.add_argument("--directory", type=Path)
    demo_command.add_argument("--journal-id")
    demo_command.add_argument("--config", type=Path, default=CONFIG / "recovery.json")
    demo_command.add_argument("--modes", type=Path, default=CONFIG / "modes.json")
    demo_command.add_argument("--fail-verification", action="store_true")
    webhook_command = commands.add_parser("webhook")
    webhook_command.add_argument("--directory", type=Path, required=True)
    webhook_command.add_argument("--port", type=int, default=9876)
    provision = commands.add_parser("provision")
    provision.add_argument("--directory", type=Path, required=True)
    for command in ("status", "reconcile"):
        management = commands.add_parser(command)
        management.add_argument("--directory", type=Path, required=True)
        management.add_argument("--journal-id", required=True)
    management.add_argument("--halt-id", required=True)
    management.add_argument("--confirm-simulation-reconciled", action="store_true", required=True)
    args = parser.parse_args()
    try:
        directory = args.directory
        if directory is None:
            if args.journal_id:
                raise ValueError("--journal-id requires --directory")
            parent = Path(".cache") / "c5-recovery"
            parent.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix="simulated-", dir=parent))
            journal = Journal.provision(directory / "recovery.sqlite3", "simulated", RECOVERY_SCOPE)
            print(f"SIMULATED new journal ID: {journal.identity}")
            return demo(args, directory, journal)
        if args.command == "provision":
            directory.mkdir(parents=True, exist_ok=True)
            journal = Journal.provision(directory / "recovery.sqlite3", "simulated", RECOVERY_SCOPE)
            print(journal.identity)
            return 0
        if args.command in {"demo", "status", "reconcile"}:
            if not args.journal_id:
                raise ValueError("opening an existing run requires --journal-id")
            journal = Journal(directory / "recovery.sqlite3", "simulated", RECOVERY_SCOPE, args.journal_id)
        if args.command == "demo":
            return demo(args, directory, journal)
        if args.command == "status":
            print(json.dumps({"state": journal.state(), "pending_alerts": journal.pending()}))
            return 0
        if args.command == "reconcile":
            print(journal.reconcile(args.halt_id, time.time()))
            return 0
        directory.mkdir(parents=True, exist_ok=True)
        log = AuditLog(directory, "simulated")
        with webhook_server(log, args.port) as server:
            print(f"SIMULATED webhook listening on 127.0.0.1:{server.server_port}/alerts", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
