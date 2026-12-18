"""Reuse the Phase 2A instrumented startup and keep only history on restart."""
import runpy
import shutil
import sys
from pathlib import Path

from automation.c4 import __main__ as cli

private = Path("/tmp/teras-phase2a")
archive = Path("/tmp/phase2bc-store")
if private.exists():
    shutil.move(private / "store", archive)
    assert {p.name for p in private.iterdir()} <= {
        "operator", "recovery", "audit.jsonl", "managed-write-attempts"}
    for path in private.iterdir():
        path.unlink()
    private.rmdir()

main = cli.main


def start_with_shared_monitor():
    sys.argv.extend(("--monitor-share", "/monitor"))
    if archive.exists():
        shutil.move(archive, private / "store")
    return main()


cli.main = start_with_shared_monitor
sys.exit(runpy.run_path("/lab/tests/phase2a_live_acceptance.py")["start"]())
