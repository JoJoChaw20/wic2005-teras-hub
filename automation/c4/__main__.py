"""C4 safe change pipeline.

  rebuild --evidence DIR   build the whole network from the intent through plan/apply,
                           prove a second plan is empty, run traffic checks, tear down
  serve                    keep one lab alive and expose the ADR-004 API on loopback
  demo --evidence DIR      run every ADR-004 safety check through the HTTP API

Run as root in the dedicated privileged lab container (image teras-c3:dev).
"""
import argparse
import os
import secrets
import signal
import sys
import time
from contextlib import ExitStack, nullcontext
from pathlib import Path

from automation.c4.runtime import CATALOG, Runtime, save, versions


def terminate(signum, frame):
    raise KeyboardInterrupt


def empty_dir(parser, path):
    path.mkdir(parents=True, exist_ok=True)
    if any(path.iterdir()):
        parser.error(f"evidence directory must be empty: {path}")
    return path


def traffic(runtime, out):
    """C3's own probes on the C4-built network: tenant reachability, identity, MTU, isolation."""
    from comparison.probes import connectivity, packet_matrix, services
    with services(runtime.lab):
        result = dict(connectivity=connectivity(runtime.lab))
        result["packet_cases"] = len(packet_matrix(runtime.lab, out / "packets"))
    return result


def rebuild(args, parser):
    out = empty_dir(parser, args.evidence)
    (out / "versions.txt").write_text(versions())
    runtime = Runtime(store=out / "store")
    summary = dict(command="python3 -m automation.c4 rebuild", passed=False)
    try:
        start = time.monotonic()
        runtime.start()
        summary["substrate_seconds"] = round(time.monotonic() - start, 2)
        plan, op = runtime.build()
        save(out / "plan-1.json", plan)
        save(out / "apply-1.json", op)
        second = runtime.engine.plan("baseline")
        save(out / "plan-2.json", second)
        if second["changes"]:
            raise AssertionError("second plan is not empty")
        summary.update(intent_fingerprint=plan["intent_fingerprint"],
                       planned_changes=len(plan["changes"]), writes=op["write_count"],
                       build_seconds=round(time.monotonic() - start, 2),
                       second_plan_changes=0,
                       observed_fingerprint=second["observed_fingerprint"])
        if not args.skip_traffic:
            summary["traffic"] = traffic(runtime, out)
        save(out / "state.json", runtime.engine.state("baseline"))
        summary["passed"] = True
        print(f"PASS rebuild: {len(plan['changes'])} changes, {op['write_count']} writes, "
              f"second plan empty; evidence {out}", flush=True)
    finally:
        save(out / "summary.json", summary)
        runtime.close(keep=out / "daemon-logs")
    return 0


def serve(args, parser):
    from security.service import TOKEN_ENV, ConfigurationError
    from automation.c4.auth import PrincipalAuth, read_token_file
    from automation.c4.service import Audit, ChangeServer
    if not 0 <= args.port <= 65535:
        parser.error("invalid listener port")
    operator = os.environ.pop(TOKEN_ENV, None)
    try:
        if args.operator_token_file is not None:
            if operator is not None:
                raise ConfigurationError("choose either the C4 operator token file or the legacy environment token")
            operator = read_token_file(args.operator_token_file)
        recovery = read_token_file(args.recovery_token_file) if args.recovery_token_file is not None else None
        auth = PrincipalAuth(operator, recovery)
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        operator = recovery = None
    extra = {}
    for item in args.intent:
        name, _, path = item.partition("=")
        if not name or not Path(path).is_file():
            parser.error("--intent needs NAME=PATH to an existing file")
        extra[name] = Path(path).resolve()
    if args.monitor and (not args.build or "baseline" in extra or args.inject_failure):
        parser.error("--monitor requires --build with the built-in baseline and no test fault")
    if args.monitor:
        # ADR-007: refuse to monitor if any probe would measure a service other than
        # the one the validated intent describes (tenant, hosts, addresses, identity).
        from automation.service_inventory import check_file
        ok, problems = check_file(CATALOG["baseline"])
        if not ok:
            parser.error("monitoring probes do not match the intent: " + "; ".join(problems))
    if args.guarded_recovery_modes is not None and (not args.monitor or not args.recovery_token_file):
        parser.error("--guarded-recovery-modes requires monitored baseline and a recovery credential")
    share = nullcontext()
    if args.monitor_share is not None:
        if not args.monitor:
            parser.error("--monitor-share requires --monitor")
        from monitoring.live_share import snapshot_share
        share = snapshot_share(args.monitor_share)
    args.audit_log.parent.mkdir(parents=True, exist_ok=True)
    audit = Audit(args.audit_log)
    runtime = Runtime(extra, fail_kind=args.inject_failure, store=args.store)
    signal.signal(signal.SIGTERM, terminate)
    try:
        with share:
            serve_runtime(args, runtime, auth, audit, ChangeServer)
    except KeyboardInterrupt:
        pass
    return 0


def serve_runtime(args, runtime, auth, audit, server_type):
    try:
        runtime.start()
        if args.build:
            runtime.build()
        with ExitStack() as lifecycle:
            if args.monitor:
                from monitoring.live_monitor import LiveMonitor
                monitor = lifecycle.enter_context(LiveMonitor(runtime.lab, runtime.lab_generation, args.monitor_share,
                                                   guarded=args.guarded_recovery_modes is not None))
                print(f"C5 monitoring status: {monitor.path}", flush=True)
            server = lifecycle.enter_context(server_type(args.bind, args.port, auth, runtime.engine, audit))
            if args.monitor:
                server.recovery.monitor = monitor
            if args.guarded_recovery_modes is not None:
                from recovery.models import Policy
                server.recovery.configure_guarded(args.guarded_recovery_modes, Policy.from_intent(CATALOG["baseline"]))
            audit.record("c4_service_started")
            print(f"C4 listening on [{args.bind}]:{server.server_port}"
                  f"{' (TEST FAULT ' + args.inject_failure + ')' if args.inject_failure else ''}",
                  flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                audit.record("c4_service_stopped")
    finally:
        runtime.close()


def main():
    parser = argparse.ArgumentParser(prog="python3 -m automation.c4", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("rebuild")
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--skip-traffic", action="store_true", help="configuration checks only")
    p = sub.add_parser("serve")
    p.add_argument("--bind", choices=("127.0.0.1", "::1"), default="127.0.0.1")
    p.add_argument("--port", type=int, default=8767)
    p.add_argument("--operator-token-file", type=Path, help="owner-only bearer credential for the operator")
    p.add_argument("--recovery-token-file", type=Path, help="owner-only credential for the protected C5 role")
    p.add_argument("--build", action="store_true", help="apply the baseline before serving")
    p.add_argument("--monitor", action="store_true", help="start namespace monitoring after --build")
    p.add_argument("--monitor-share", type=Path, help="dedicated shared snapshot directory for the live exporter")
    p.add_argument("--guarded-recovery-modes", type=Path,
                   help="explicit opt-in to narrowly scoped recovery, controlled by this private mode file")
    p.add_argument("--intent", action="append", default=[], metavar="NAME=PATH",
                   help=f"extra catalog entry (built in: {', '.join(CATALOG)})")
    p.add_argument("--inject-failure", metavar="KIND[:N]",
                   help="TEST ONLY: fail the Nth write of KIND once (e.g. flows, admission:2)")
    p.add_argument("--audit-log", type=Path, default=Path("/tmp/teras-c4/audit.jsonl"))
    p.add_argument("--store", type=Path, default=Path("/tmp/teras-c4/store"),
                   help="plan and operation history (kept across restarts)")
    p = sub.add_parser("demo")
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--skip-traffic", action="store_true")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("run as root inside the dedicated privileged lab container")
    if args.command == "rebuild":
        return rebuild(args, parser)
    if args.command == "serve":
        return serve(args, parser)
    from automation.c4.demo import run
    out = empty_dir(parser, args.evidence)
    return run(out, token=secrets.token_urlsafe(32), skip_traffic=args.skip_traffic,
               traffic=traffic)


if __name__ == "__main__":
    sys.exit(main())
