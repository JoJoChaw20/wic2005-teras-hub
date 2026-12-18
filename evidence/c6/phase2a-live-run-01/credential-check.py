"""Exercise real C4 CLI admission with a runtime tripwire and private credentials."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

from automation.c4 import __main__ as cli
from security.service import TOKEN_ENV

with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    operator, recovery = (secrets.token_urlsafe(32) for _ in range(2))
    def file(name, value, mode=0o600):
        path = directory / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(value)
        return path

    op = file("op", operator)
    rec = file("rec", recovery)
    same = file("same", operator)
    empty = file("empty", "")
    bad = file("malformed", "not a valid token")
    wide = file("wide", recovery, 0o644)
    wide.chmod(0o644)
    link = directory / "link"
    link.symlink_to(rec)
    missing = directory / "missing"
    fixtures = (
        ("no operator selected", None, None, {}),
        ("identical credentials", op, same, {}),
        ("empty recovery credential", op, empty, {}),
        ("empty operator credential", empty, rec, {}),
        ("malformed recovery credential", op, bad, {}),
        ("malformed operator credential", bad, rec, {}),
        ("missing operator file", missing, rec, {}),
        ("missing recovery file", op, missing, {}),
        ("insecure recovery permissions", op, wide, {}),
        ("insecure operator permissions", wide, rec, {}),
        ("symlinked recovery file", op, link, {}),
        ("symlinked operator file", link, rec, {}),
        ("conflicting environment and file", op, rec, {TOKEN_ENV: operator}),
    )
    for label, op_path, rec_path, env in fixtures:
        argv = ["c4", "serve"]
        for option, path in (("--operator-token-file", op_path), ("--recovery-token-file", rec_path)):
            if path is not None:
                argv.extend((option, str(path)))
        capture = StringIO()
        with (patch.object(sys, "argv", argv), patch.dict(os.environ, env, clear=True),
              patch.object(cli, "Runtime") as runtime, redirect_stderr(capture), redirect_stdout(capture)):
            status = cli.main()
            runtime.assert_not_called()
        details = capture.getvalue().strip()
        assert status == 1 and details and operator not in details and recovery not in details
        print(json.dumps({"fixture": label, "exit": status, "runtime_started": False, "safe_error": details}))
