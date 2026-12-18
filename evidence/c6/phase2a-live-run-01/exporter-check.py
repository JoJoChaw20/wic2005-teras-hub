"""Read-only representative Phase 1 compatibility check in the isolated exporter."""
import errno
import json
import os
from pathlib import Path
import socket
import time
from urllib.request import urlopen

assert (os.getuid(), os.getgid()) == (65534, 65534)
assert [name for _, name in socket.if_nameindex()] == ["lo"]
assert not Path("/tmp/teras-phase2a").exists()
root = Path("/monitor")
assert os.statvfs(root).f_flag & os.ST_RDONLY
assert sorted(p.name for p in root.iterdir() if not p.name.startswith(".status-")) == [
    ".writer", "session.json", "status.json"]
for file in (root / "status.json", root / "session.json"):
    info = file.stat()
    assert (info.st_uid, info.st_gid, info.st_mode & 0o777) == (0, 65534, 0o640)
    json.loads(file.read_text())
    try:
        fd = os.open(file, os.O_WRONLY)
    except OSError as error:
        assert error.errno in (errno.EACCES, errno.EROFS)
    else:
        os.close(fd)
        raise AssertionError("Unexpected write access")
try:
    with socket.create_connection(("127.0.0.1", 8767), timeout=2):
        raise AssertionError("Unexpected C4 listener in exporter namespace")
except ConnectionRefusedError:
    pass
for _ in range(25):
    with urlopen("http://127.0.0.1:9108/metrics", timeout=3) as response:
        data = response.read().decode("utf-8")
    if 'teras_live_collector_up{environment="live"} 1.0' in data:
        break
    time.sleep(1)
assert 'teras_live_collector_up{environment="live"} 1.0' in data
assert 'teras_live_history_valid{environment="live"} 1.0' in data
for key in ("teras_probe_link_up", "teras_live_service_up", "teras_live_policy_denial"):
    points = [line for line in data.splitlines() if line.startswith(key + "{")]
    assert len(points) == 2 and all(row.endswith(" 1.0") for row in points)
print(json.dumps({"uid": os.getuid(), "gid": os.getgid(), "interfaces": ["lo"],
                  "c4_port": "connection refused in exporter namespace",
                  "credential_path_exposed": False, "mount_read_only": True, "history_valid": True}))
print(data, end="")
