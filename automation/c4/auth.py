"""C4 role authentication using the C6 bearer token contract."""

import hashlib
import os
import stat

from security.service import ConfigurationError, TokenAuth, bearer_digest

OPERATOR = "operator"
RECOVERY = "c5"


class PrincipalAuth:
    def __init__(self, operator_token, recovery_token=None):
        self.operator = TokenAuth(operator_token)
        self.recovery = TokenAuth(recovery_token) if recovery_token is not None else None
        if self.recovery and self.operator.matches_digest(hashlib.sha256(recovery_token.encode("ascii")).digest()):
            raise ConfigurationError("C4 operator and recovery credentials must be distinct")

    def authenticate(self, headers):
        candidate = bearer_digest(headers)
        if candidate is None:
            return None
        operator = self.operator.matches_digest(candidate)
        recovery = self.recovery is not None and self.recovery.matches_digest(candidate)
        if operator:
            return OPERATOR
        return RECOVERY if recovery else None


def read_token_file(path):
    """Read a small owner-only credential without following links."""
    path = path.absolute()
    try:
        before = path.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1 or before.st_uid != os.geteuid()
                or stat.S_IMODE(before.st_mode) not in (0o400, 0o600)):
            raise ValueError
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not os.path.samestat(before, opened)
                    or opened.st_mode != before.st_mode or opened.st_uid != before.st_uid
                    or opened.st_nlink != 1 or path.resolve(strict=True) != path
                    or not os.path.samestat(path.lstat(), opened)):
                raise ValueError
            # At most one terminal newline from a text editor or file writer.
            return stream.read(131).decode("ascii").removesuffix("\n")
    except (OSError, RuntimeError, ValueError):
        raise ConfigurationError("C4 credential file must be readable, owner-only, regular and unlinked") from None
