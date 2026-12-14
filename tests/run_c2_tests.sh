#!/bin/sh
# Inside the C2 lab image. Run in an empty, dedicated evidence directory.
set -eu
cd /lab
out="${1:-/evidence}"
mkdir -p "$out"
if [ -n "$(ls -A "$out")" ]; then
    echo "Evidence directory is not empty: $out" >&2
    exit 1
fi
export PYTHONDONTWRITEBYTECODE=1
export PYTHONUNBUFFERED=1
date -u
uname -sr
dpkg-query -W frr mininet iproute2 openvswitch-switch tcpdump python3-scapy ethtool libyang2-tools libyang-tools 2>/dev/null || true
if [ -r /proc/config.gz ]; then
    zgrep 'CONFIG_IP_ROUTE_MULTIPATH' /proc/config.gz || true
fi
echo 'MODEL: check topology, rendered configuration, route parsing and expected failures.'
python3 -m unittest discover -s tests -p test_c2_model.py -v
python3 topology/c2_lab.py plan > "$out/plan.txt"
echo 'SMOKE: all six directions, distinct namespaces, FULL peers, two equal-cost paths and spine ICMP.'
python3 topology/c2_lab.py smoke --evidence "$out/smoke"
echo 'FULL LAB: repeat smoke, verify tenants and inject one outage at a time.'
python3 topology/c2_lab.py test --evidence "$out/live"
date -u
