"""Use the Phase 2 instrumented lab with a separately owned observer credential."""

import os
import runpy
from pathlib import Path

from automation.c4 import __main__ as cli


main = cli.main
private = Path("/tmp/teras-phase2a")
observer = Path("/tmp/teras-phase3-reader")


def start():
    observer.mkdir(mode=0o755, exist_ok=True)
    credential = observer / "recovery"
    credential.unlink(missing_ok=True)
    with os.fdopen(os.open(credential, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), "wb") as out:
        out.write((private / "recovery").read_bytes())
        os.fchown(out.fileno(), 65534, 65534)
    return main()


cli.main = start
runpy.run_path("/lab/evidence/c5-c6/phase2bc-run-01/bootstrap.py", run_name="__main__")
