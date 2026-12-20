"""Dedicated directory shared by the C4 collector and read-only exporter."""

import os
from contextlib import contextmanager

READER_GID = 65534
SESSION_FILE = "session.json"
STATUS_FILE = "status.json"
RESEARCH_SESSION_FILE = "research-session.json"
RESEARCH_STATUS_FILE = "research-status.json"
LOCK_FILE = ".writer"


@contextmanager
def snapshot_share(directory):
    # The directory is a dedicated Linux volume, owned by the C4 process.
    import fcntl

    if not directory.is_absolute() or directory.is_symlink() or not directory.is_dir():
        raise ValueError("monitor share must be a dedicated, existing absolute directory")
    allowed = {SESSION_FILE, STATUS_FILE, RESEARCH_SESSION_FILE, RESEARCH_STATUS_FILE, LOCK_FILE}
    if any(entry.name not in allowed and not entry.name.startswith(".status-")
           for entry in directory.iterdir()):
        raise ValueError("monitor share contains unrelated files")
    lock = directory / LOCK_FILE
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.chown(directory, 0, READER_GID)
        directory.chmod(0o750)
        # Clear the previous session before the new lab is built.
        (directory / SESSION_FILE).unlink(missing_ok=True)
        (directory / STATUS_FILE).unlink(missing_ok=True)
        (directory / RESEARCH_SESSION_FILE).unlink(missing_ok=True)
        (directory / RESEARCH_STATUS_FILE).unlink(missing_ok=True)
        for leftover in directory.glob(".status-*"):
            leftover.unlink()
        try:
            yield
        finally:
            (directory / SESSION_FILE).unlink(missing_ok=True)
            (directory / STATUS_FILE).unlink(missing_ok=True)
            (directory / RESEARCH_SESSION_FILE).unlink(missing_ok=True)
            (directory / RESEARCH_STATUS_FILE).unlink(missing_ok=True)
    finally:
        os.close(fd)
