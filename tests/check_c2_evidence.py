"""Offline sanity checks for the C2 runner's standard tcpdump PCAP files."""

import argparse
import json
import re
import struct
from collections import Counter
from pathlib import Path

TENANT = {"a1": 100, "a2": 100, "b1": 200, "b2": 200, "sensor": 300, "cctv": 300, "door": 300}
PHASES = ["baseline"] + [
    f"{state}-{fault}"
    for fault in ("link-1", "spine-s1", "spine-s2")
    for state in ("down", "restored")
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def packets(path, *, allow_filter_surplus=False):
    """Check for truncated records and reconcile files with tcpdump counters."""
    data = path.read_bytes()
    endian = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}.get(data[:4])
    require(endian and len(data) >= 24, f"Expected classic PCAP: {path}")
    pos = 24
    frames = []
    while pos < len(data):
        require(pos + 16 <= len(data), f"Short packet header: {path}")
        captured, length = struct.unpack_from(endian + "II", data, pos + 8)
        pos += 16
        require(captured == length and pos + length <= len(data), f"Truncated frame: {path}")
        frames.append(data[pos : pos + length])
        pos += length
    stats = read(path.with_name("capture.json"))[path.stem]
    counts = re.search(
        r"^(\d+) packets? captured\n(\d+) packets? received by filter\n"
        r"(\d+) packets? dropped by kernel$",
        stats["stats"],
        re.MULTILINE,
    )
    require(counts, f"Missing tcpdump counters: {path}")
    captured, filtered, dropped = map(int, counts.groups())
    require(
        stats["exit"] == 0 and captured == len(frames) and dropped == 0,
        f"Unreliable capture: {path} ({len(frames)} records) {stats}",
    )
    # The filter can count packets still unread at SIGINT. Only a positive
    # observation can stand on its own when some matches were not processed.
    if filtered != captured:
        require(
            allow_filter_surplus and 0 < captured < filtered,
            f"Capture/filter count mismatch: {path} {stats}",
        )
        print(f"WARNING {path}: {captured} saved, {filtered} counted by filter, 0 kernel drops")
    return frames


def audit_phase(root):
    # Unknown unicast may also reach another port in the sender's own segment.
    # Check every observation for a foreign source, even on non-target ports.
    for node, tenant in TENANT.items():
        counts = Counter()
        path = root / "isolation" / f"{node}.pcap"
        for frame in packets(path):
            marker = re.search(rb"TERAS-\d+/(\w+)/(\w+)/(ipv[46])", frame)
            require(marker, f"Missing UDP marker: {path}")
            src, dst, family = (value.decode("ascii") for value in marker.groups())
            require(TENANT[src] == tenant, f"Foreign sender {src} observed by {node} in {path}")
            counts[src, dst, family] += 1
        for peer, remote in TENANT.items():
            if node == peer:
                continue
            for family in ("ipv4", "ipv6"):
                require(
                    counts[node, peer, family] == 2,
                    f"Missing sent probe to {peer} {family}: {path}",
                )
                seen = counts[peer, node, family]
                require(
                    (seen > 0) == (remote == tenant),
                    f"Unexpected delivery from {peer} {family}: {path}",
                )

    totals = read(root / "vxlan" / "summary.json")
    for spine in ("s1", "s2"):
        path = root / "vxlan" / f"{spine}.pcap"
        offline = root.name == f"down-spine-{spine}"
        frames = packets(path, allow_filter_surplus=not offline)
        require(len(frames) == sum(totals[spine].values()), f"VXLAN count mismatch: {path}")
        if offline:
            require(not frames, f"Offline spine carried traffic: {path}")
    seen = {int(vni) for entries in totals.values() for vni, count in entries.items() if count}
    require(seen == set(TENANT.values()), f"Unexpected VNI set: {root}")
    print(root.name, totals)


def audit(base):
    live = base / "data" / "live"
    rows = read(live / "checks.json")
    require(all(r["passed"] for r in rows), "Failed check in checks.json")
    counts = Counter(r["phase"] for r in rows)
    require(
        counts == dict(zip(PHASES, [115, 116, 116, 116, 116, 116, 117])),
        f"Incomplete phases: {counts}",
    )
    for row in rows:
        if row["test"].startswith(("failover-", "restore-")):
            detail = row["detail"]
            require(detail["actual"] == detail["expected"], f"Fabric mismatch: {row['test']}")
            print(row["test"], detail["observed_s"], "seconds,", detail["failed_probes"], "misses")
    require(
        rows[-1]["test"] == "final-fabric" and (live / "final-state.json").exists(),
        "Missing final fabric state",
    )
    for mode in ("smoke", "live"):
        folder = base / "data" / mode
        require(not (folder / "error.txt").exists(), f"Runner failed: {folder}")
        counts = [len(packets(folder / "underlay" / f"{spine}.pcap")) for spine in ("s1", "s2")]
        require(sum(counts) > 0, f"Empty ICMP captures: {folder}")
    for phase in PHASES:
        audit_phase(live / phase)
    print(f"PASS {len(rows)} checks, {len(PHASES)} phases, {4 + 9 * len(PHASES)} PCAP files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Run directory containing data/smoke and data/live")
    audit(parser.parse_args().run)
