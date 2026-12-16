#!/bin/sh
# Full baseline followed by the requested C3 run; inside the dedicated image.
# Default: five paired rounds with faults. Argument "openflow" runs a diagnostic
# on a kernel without nftables bridge support; it is not a paired comparison.
set -eu
cd /lab
out="${1:-/evidence/data}"
mode="${2:-both}"
case "$mode" in both|openflow) ;; *) echo 'Use both or openflow' >&2; exit 2 ;; esac
mkdir -p "$out"
test -z "$(ls -A "$out")" || { echo 'Use an empty evidence directory' >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
python3 -m unittest discover -s tests -p 'test_c3_*.py' -v
sh tests/run_c1_tests.sh
if [ "$mode" = both ]; then python3 -m comparison.environment; fi
sh tests/run_c2_tests.sh "$out/c2"
if [ "$mode" = both ]; then
    python3 -m comparison.run --evidence "$out/c3" --rounds 5 --samples 10 --faults
    python3 -m comparison.evidence "$out/c3"
else
    python3 -m comparison.run --backend openflow --evidence "$out/c3" --rounds 1 --samples 10 --faults
    python3 -m comparison.evidence "$out/c3" --minimum-rounds 1 --allow-single-backend
fi
python3 -m comparison.summarize "$out/c3"
