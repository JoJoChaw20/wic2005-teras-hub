"""Run the host-loopback C6 management service."""

import argparse
import os
import shutil
import signal
import sys
from pathlib import Path

from .service import Audit, ConfigurationError, ManagementServer, TOKEN_ENV, TokenAuth
from .validation import C1Validation


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("invalid command-line options")


def terminate(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = Parser(description=__doc__)
    parser.add_argument("--bind", choices=("127.0.0.1", "::1"), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--audit-log", type=Path, default=Path(".cache/c6/audit.jsonl"))
    args = parser.parse_args()
    try:
        # Leave the token out of the environment inherited by C1's yanglint.
        auth = TokenAuth(os.environ.pop(TOKEN_ENV, None))
        if shutil.which("yanglint") is None:
            raise ConfigurationError("C1 requires yanglint on the trusted service PATH")
        args.audit_log.parent.mkdir(parents=True, exist_ok=True)
        audit = Audit(args.audit_log)
        with ManagementServer(args.bind, args.port, auth, C1Validation(), audit) as server:
            signal.signal(signal.SIGTERM, terminate)
            audit.record("service_started")
            try:
                print(f"C6 listening on [{args.bind}]:{server.server_port}", flush=True)
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                audit.record("service_stopped")
        return 0
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
    except (OSError, RuntimeError):
        print("C6 could not open the listener or audit log", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
