#!/bin/sh
# C4 inside the lab image (teras-c3:dev): unit tests, one rebuild, then the API demo.
# Use an empty evidence directory. Needs a privileged container (namespaces, veth, VXLAN).
set -eu
cd /lab
out="${1:-/evidence/data}"
mkdir -p "$out"
test -z "$(ls -A "$out")" || { echo 'Use an empty evidence directory' >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
date -u
uname -sr
dpkg-query -W frr mininet iproute2 openvswitch-switch libyang2-tools python3-scapy 2>/dev/null || true
echo 'UNIT: engine, ordering, refusals, rollback and HTTP contract on a fake network.'
python3 -m unittest discover -s tests -p 'test_c4_*.py' -v
echo 'REBUILD: whole network from the intent through plan/apply; second plan must be empty.'
python3 -m automation.c4 rebuild --evidence "$out/rebuild"
echo 'DEMO: every ADR-004 safety check through the authenticated HTTP API on a live lab.'
python3 -m automation.c4 demo --evidence "$out/demo"
date -u
