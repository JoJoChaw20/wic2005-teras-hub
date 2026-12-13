"""Durable writer admission, reconciliation and recovery notifications."""

import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path


class Journal:
    VERSION = 1
    COLUMNS = {
        "recovery_state": ("id", "identity", "environment", "scope", "active", "halted"),
        "attempts": ("id", "started"),
        "outcomes": ("id", "finished", "status", "reason", "notification", "reconciles"),
    }

    def __init__(self, path, environment, scope, identity):
        self.path = Path(path).absolute()
        self.environment = environment
        self.scope = scope
        self.identity = identity
        with self.transaction(write=False) as db:
            if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("invalid recovery journal")
            for table, expected in self.COLUMNS.items():
                columns = tuple(row[1] for row in db.execute(f"PRAGMA table_info({table})"))
                if columns != expected:
                    raise ValueError("invalid recovery journal schema")

    @classmethod
    def provision(cls, path, environment, scope):
        if environment != "simulated" or not scope:
            raise ValueError("only an explicitly scoped simulated journal can be provisioned")
        path = Path(path).absolute()
        identity = uuid.uuid4().hex
        with path.open("xb"):
            pass
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""BEGIN IMMEDIATE;
                CREATE TABLE recovery_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1), identity TEXT NOT NULL,
                    environment TEXT NOT NULL, scope TEXT NOT NULL, active TEXT, halted TEXT
                );
                CREATE TABLE attempts (id TEXT PRIMARY KEY, started REAL NOT NULL);
                CREATE TABLE outcomes (
                    id TEXT PRIMARY KEY, finished REAL NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL,
                    notification TEXT CHECK (notification IN ('pending', 'delivered')), reconciles TEXT
                );
            """)
            db.execute("INSERT INTO recovery_state VALUES (1, ?, ?, ?, NULL, NULL)", (identity, environment, scope))
            db.execute(f"PRAGMA user_version = {cls.VERSION}")
        file = path.stat()
        return cls(path, environment, scope, f"{identity}:{file.st_dev}:{file.st_ino}")

    @contextmanager
    def transaction(self, *, write=True):
        database_id, separator, file_id = self.identity.partition(":")
        file = self.path.stat()
        if not separator or not file.st_ino or file_id != f"{file.st_dev}:{file.st_ino}":
            raise ValueError("journal file identity does not match")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0.25)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if db.execute("PRAGMA user_version").fetchone() != (self.VERSION,) or db.execute(
                "SELECT identity, environment, scope FROM recovery_state WHERE id = 1",
            ).fetchone() != (database_id, self.environment, self.scope):
                raise ValueError("journal identity, environment, scope or schema does not match")
            yield db

    def state(self):
        with self.transaction(write=False) as db:
            active, halted = db.execute("SELECT active, halted FROM recovery_state WHERE id = 1").fetchone()
            operation = db.execute("SELECT started FROM attempts WHERE id = ?", (active,)).fetchone()
            terminal = db.execute("SELECT status, reason FROM outcomes WHERE id = ?", (halted,)).fetchone()
            return {"active": active, "attempt_started": operation[0] if operation else None,
                    "halted": halted, "halt_reason": terminal[1] if terminal else None}

    def pending(self):
        with self.transaction(write=False) as db:
            return db.execute("SELECT id, reason FROM outcomes WHERE notification = 'pending' ORDER BY finished, id").fetchall()

    def mark_delivered(self, operation_id):
        with self.transaction() as db:
            db.execute("UPDATE outcomes SET notification = 'delivered' WHERE id = ? AND notification = 'pending'",
                       (operation_id,))

    def claim(self, operation_id, now, settings):
        with self.transaction() as db:
            active, halted = db.execute("SELECT active, halted FROM recovery_state WHERE id = 1").fetchone()
            if halted:
                return "recovery_halted"
            if active:
                return "writer_active"
            last, = db.execute("SELECT MAX(started) FROM attempts").fetchone()
            if last is not None and now - last < settings.cooldown:
                return "cooldown"
            count, = db.execute("SELECT COUNT(*) FROM attempts WHERE started > ?",
                                (now - settings.attempt_window,)).fetchone()
            if count >= settings.max_attempts:
                return "attempt_limit"
            db.execute("UPDATE recovery_state SET active = ? WHERE id = 1", (operation_id,))
        return None

    def begin_attempt(self, operation_id, now):
        with self.transaction() as db:
            if db.execute("SELECT active, halted FROM recovery_state WHERE id = 1").fetchone() != (operation_id, None):
                raise RuntimeError("recovery claim lost or halted")
            db.execute("INSERT INTO attempts VALUES (?, ?)", (operation_id, now))

    def can_apply(self, operation_id):
        with self.transaction(write=False) as db:
            return db.execute("SELECT active, halted FROM recovery_state WHERE id = 1").fetchone() == (operation_id, None)

    @staticmethod
    def record(db, operation_id, now, status, reason, notify=False, reconciles=None):
        db.execute("INSERT INTO outcomes VALUES (?, ?, ?, ?, ?, ?)",
                   (operation_id, now, status, reason, "pending" if notify else None, reconciles))

    def latch(self, operation_id, now, reason):
        with self.transaction() as db:
            self.record(db, operation_id, now, "halted", reason, True)
            db.execute("UPDATE recovery_state SET halted = COALESCE(halted, ?) WHERE id = 1", (operation_id,))

    def finish(self, operation_id, now, status, reason, *, notify=False, cancelled=False):
        with self.transaction() as db:
            halted = operation_id if status == "halted" else None
            cursor = db.execute(
                "UPDATE recovery_state SET active = NULL, halted = COALESCE(halted, ?) WHERE id = 1 AND active = ?",
                (halted, operation_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("recovery claim lost")
            if cancelled:
                db.execute("DELETE FROM attempts WHERE id = ?", (operation_id,))
            self.record(db, operation_id, now, status, reason, notify)

    def reconcile(self, halted_id, now):
        """Record explicit simulator reconciliation of a completed halt."""
        with self.transaction() as db:
            if (self.environment != "simulated" or not halted_id or db.execute(
                    "SELECT active, halted FROM recovery_state WHERE id = 1",
            ).fetchone() != (None, halted_id)):
                raise ValueError("reconciliation requires the exact terminal halt ID and no unresolved claim")
            operation_id = uuid.uuid4().hex
            self.record(db, operation_id, now, "reconciled", "operator_confirmed", reconciles=halted_id)
            db.execute("UPDATE recovery_state SET halted = NULL WHERE id = 1")
        return operation_id
