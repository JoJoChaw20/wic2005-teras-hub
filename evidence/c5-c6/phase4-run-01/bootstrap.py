"""Dedicated, instrumented laboratory startup. The private mode starts disabled."""

import json
import os
from pathlib import Path
import runpy
import sys

from automation.c4 import __main__ as cli


LAB = Path("/tmp/teras-phase4-lab")
MODES = LAB / "protected-modes.json"
CLIENT = Path("/tmp/teras-phase4-scheduler")
main = cli.main


def mode(enabled=False, manual_change=False):
    temp = LAB / ".new-modes"
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump(dict(recovery_enabled=enabled, manual_change=manual_change, halted=False), stream)
    temp.replace(MODES)


def start():
    LAB.mkdir(mode=0o700, exist_ok=True)
    CLIENT.mkdir(mode=0o700, exist_ok=True)
    os.chown(CLIENT, 65534, 65534)
    mode()
    sys.argv.extend(("--guarded-recovery-modes", str(MODES)))
    return main()


if __name__ == "__main__":
    cli.main = start
    runpy.run_path("/lab/evidence/c5-c6/phase3-run-01/bootstrap.py", run_name="__main__")
