"""C4-side durable correlation, independent of C5's scheduling journal."""

import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path


class RecoveryStore:
    def __init__(self, root):
        import fcntl

        self.directory = Path(root) / "protected-recovery"
        self.directory.mkdir(mode=0o700, exist_ok=True)
        info = self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
            raise ValueError("protected recovery directory is not private")
        self.path = self.directory / "operations.sqlite"
        lock = self.directory / "writer.lock"
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            self.fd = os.open(lock, flags | os.O_CREAT | os.O_EXCL, 0o600)
            provision = True
        except FileExistsError:
            self.fd = os.open(lock, flags)
            provision = False
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if provision:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
                raise ValueError("invalid protected recovery journal file")
            self.identity = info.st_dev, info.st_ino
            with self.transaction() as db:
                if provision:
                    db.execute("CREATE TABLE operations (id TEXT PRIMARY KEY, digest TEXT NOT NULL, "
                               "status TEXT NOT NULL, record TEXT NOT NULL)")
                    db.execute("PRAGMA user_version = 1")
                if db.execute("PRAGMA user_version").fetchone() != (1,):
                    raise ValueError("unknown protected recovery journal version")
                for operation, status, raw in db.execute(
                        "SELECT id, status, record FROM operations WHERE status IN ('admitted','executing')"
                ).fetchall():
                    record = json.loads(raw)
                    record.update(status="uncertain" if status == "executing" else "interrupted",
                                  reason="service_restarted", writes=None if status == "executing" else 0)
                    db.execute("UPDATE operations SET status=?, record=? WHERE id=?",
                               (record["status"], json.dumps(record), operation))
            if provision:
                for directory in (self.directory, self.directory.parent):
                    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
        except BaseException:
            self.close()
            raise

    def close(self):
        os.close(self.fd)

    @contextmanager
    def transaction(self, *, write=True):
        info = self.path.lstat()
        if (info.st_dev, info.st_ino) != self.identity:
            raise ValueError("protected recovery journal was replaced")
        with closing(sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw",
                                     uri=True, timeout=0.25)) as db, db:
            db.execute("PRAGMA synchronous = FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def lookup(self, operation):
        with self.transaction(write=False) as db:
            row = db.execute("SELECT digest, record FROM operations WHERE id=?", (operation,)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def blocked(self):
        with self.transaction(write=False) as db:
            return db.execute("SELECT 1 FROM operations WHERE status IN "
                              "('admitted','executing','uncertain','failed') LIMIT 1").fetchone() is not None

    def attempts(self, cutoff_ns):
        with self.transaction(write=False) as db:
            return db.execute(
                "SELECT MAX(started), COALESCE(SUM(started > ?), 0) FROM "
                "(SELECT json_extract(record, '$.execution_started_at_unix_ns') AS started "
                "FROM operations WHERE status = 'verified')", (cutoff_ns,)
            ).fetchone()

    def insert(self, digest, record):
        with self.transaction() as db:
            db.execute("INSERT INTO operations VALUES (?, ?, ?, ?)",
                       (record["operation_id"], digest, record["status"], json.dumps(record)))

    def transition(self, record, previous):
        with self.transaction() as db:
            changed = db.execute("UPDATE operations SET status=?, record=? WHERE id=? AND status=?",
                                 (record["status"], json.dumps(record), record["operation_id"], previous))
            if changed.rowcount != 1:
                raise ValueError("protected recovery operation changed")
