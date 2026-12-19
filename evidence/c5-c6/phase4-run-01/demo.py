"""Operator commands for the isolated Phase 4 demonstration lab."""

import argparse
import json
import sqlite3
from pathlib import Path

from bootstrap import LAB, mode
from fault_rule10 import inject, readback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("enable", "disable", "status", "fault", "operations"))
    args = parser.parse_args()
    if not LAB.is_dir():
        parser.error("dedicated Phase 4 lab marker is missing")
    if args.command in ("enable", "disable"):
        mode(enabled=args.command == "enable")
    if args.command == "fault":
        print(json.dumps(inject(), indent=2))
    elif args.command == "operations":
        path = Path("/tmp/teras-phase2a/store/protected-recovery/operations.sqlite")
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            print(json.dumps([json.loads(row[0]) for row in db.execute("SELECT record FROM operations")], indent=2))
    else:
        state = readback()
        print(json.dumps({field: state[field] for field in ("scope", "admission_enabled", "admission_reason",
                          "observation_safety", "lab_generation", "intent_fingerprint", "observed_fingerprint",
                          "monitoring")}, indent=2))


if __name__ == "__main__":
    main()
