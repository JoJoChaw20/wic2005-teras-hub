import errno
import json
import os
from pathlib import Path

root = Path("/monitor")
result = {}
assert (os.getuid(), os.getgid()) == (65534, 65534)
assert sorted(p.name for p in root.iterdir()) == [".writer", "session.json", "status.json"]
for target, mode in ((root, 0o750), (root / "status.json", 0o640), (root / "session.json", 0o640)):
    stat = target.stat()
    assert (stat.st_uid, stat.st_gid, stat.st_mode & 0o777) == (0, 65534, mode)
    if target.is_file():
        json.loads(target.read_text())
        # Opening without O_TRUNC cannot change an active snapshot even if permissions regress.
        try:
            fd = os.open(target, os.O_WRONLY)
        except OSError as exc:
            assert exc.errno in (errno.EROFS, errno.EACCES)
            result[target.name] = str(exc)
        else:
            os.close(fd)
            raise AssertionError("Snapshot is writable")
assert os.statvfs(root).f_flag & os.ST_RDONLY
print(json.dumps(result))
