"""Read an approved intent snapshot and hand it to the existing C1 validator."""

import os
import re
import stat
import tempfile
from pathlib import Path
from types import MappingProxyType

from automation.validate import validate


ROOT = Path(__file__).resolve().parents[1]
INTENTS = MappingProxyType({
    "baseline": Path("intent/teras-hub.yaml"),
    "invalid-example": Path("intent/examples/bad-tenant-in-management.yaml"),
})
MAX_INTENT_BYTES = 256 * 1024


class IntentUnavailable(Exception):
    """An approved checkout file could not be safely read."""


class ValidationUnavailable(Exception):
    """The local validator could not produce a valid verdict."""


class C1Validation:
    """Read-only adapter. A future C4 change adapter has a separate contract."""

    def __init__(self, root=ROOT):
        self.root = root.resolve(strict=True)

    def _snapshot(self, intent):
        path = self.root / INTENTS[intent]
        try:
            if path.resolve(strict=True) != path:
                raise IntentUnavailable
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise IntentUnavailable
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            flags |= getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(path, flags), "rb") as stream:
                opened = os.fstat(stream.fileno())
                if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                        or not os.path.samestat(before, opened) or path.resolve(strict=True) != path
                        or not os.path.samestat(path.lstat(), opened)):
                    raise IntentUnavailable
                data = stream.read(MAX_INTENT_BYTES + 1)
            if len(data) > MAX_INTENT_BYTES:
                raise IntentUnavailable
            return data
        except (OSError, RuntimeError):
            raise IntentUnavailable from None

    def validate_intent(self, intent):
        snapshot = self._snapshot(intent)
        # C1 receives only a private, server-created file. The request cannot
        # supply a filesystem path or command-line argument.
        with tempfile.TemporaryDirectory(prefix="teras-c6-") as directory:
            path = Path(directory) / "intent.yaml"
            path.write_bytes(snapshot)
            valid, _, fingerprint = validate(path)
        if valid is False:
            return None
        if valid is not True or not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ValidationUnavailable
        return fingerprint
