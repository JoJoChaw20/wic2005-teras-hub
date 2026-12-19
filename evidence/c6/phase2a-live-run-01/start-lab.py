"""Extend the reviewed harness for the approved shared and operator-only scenarios."""
import os
import runpy
import shutil
import sys
from pathlib import Path

from automation.c4 import __main__ as cli

START = runpy.run_path("/lab/tests/phase2a_live_acceptance.py")["start"]
PRIVATE = Path("/tmp/teras-phase2a")
ARCHIVE = Path("/tmp/teras-phase2a-first-store")
DRAFT = PRIVATE / "catalog-baseline.yaml"
original_main = cli.main

if PRIVATE.exists():
    assert not ARCHIVE.exists()
    shutil.move(PRIVATE / "store", ARCHIVE)
    for name in ("operator", "recovery", "audit.jsonl", "managed-write-attempts", DRAFT.name):
        (PRIVATE / name).unlink()
    PRIVATE.rmdir()


def configured_main():
    DRAFT.write_bytes(Path("/lab/intent/teras-hub.yaml").read_bytes())
    sys.argv.extend(("--monitor-share", "/monitor", "--intent", f"acceptance-copy={DRAFT}"))
    if ARCHIVE.exists():
        shutil.move(ARCHIVE, PRIVATE / "store")
        offset = sys.argv.index("--recovery-token-file")
        del sys.argv[offset:offset + 2]
        (PRIVATE / "recovery").unlink()
    return original_main()


cli.main = configured_main
sys.exit(START())
