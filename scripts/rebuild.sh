#!/bin/sh
# One command: build the lab images and rebuild the whole network from the intent through C4.
# Usage (repository root, Docker running): sh scripts/rebuild.sh
set -eu
docker build -q -f topology/Dockerfile -t teras-c2:clean topology
docker build -q -f comparison/Dockerfile -t teras-c3:dev comparison
out="$PWD/.cache/c4-rebuild-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$out"
docker run --rm --network none --privileged -v "$PWD:/lab:ro" -v "$out:/evidence" teras-c3:dev \
    python3 -m automation.c4 rebuild --evidence /evidence/rebuild 2>&1 | tee "$out/run.txt"
echo "Evidence: $out"
