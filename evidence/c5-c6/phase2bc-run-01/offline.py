"""Run the repository's existing nonprivileged regression entry points."""
from pathlib import Path
import subprocess


def run(*args):
    print("+", " ".join(args) if args[0] != "sh" else "sh tests/run_c1_tests.sh (normalized line endings)", flush=True)
    subprocess.run(args, check=True)


run("pyang", "--strict", "yang/teras-hub.yang")
run("sh", "-c", Path("tests/run_c1_tests.sh").read_text(), "tests/run_c1_tests.sh")
for directory, pattern in (
    ("tests", "test_c2_model.py"), ("tests", "test_c3_*.py"), ("tests", "test_c4_*.py"),
    ("monitoring/tests", "test_live_monitor.py"), ("monitoring/tests", "test_live_history.py"),
    ("monitoring/tests", "test_live_config.py"), ("recovery/tests", "test*.py"), ("security/tests", "test*.py"),
):
    run("python3", "-B", "-m", "unittest", "discover", "-s", directory, "-p", pattern, "-v")
