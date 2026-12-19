"""Compare final Docker inventory with the captured preflight."""
import re
from pathlib import Path

from acceptance import OUT, body

before = (OUT / "docker-preflight.txt").read_text(encoding="utf-8-sig").splitlines()
section = "containers"
expected = {kind: set() for kind in ("containers", "images", "networks", "volumes")}
for line in before:
    columns = line.split()
    if not columns:
        continue
    if line.startswith("NETWORK ID"):
        section = "networks"
    elif line.startswith("DRIVER "):
        section = "volumes"
    elif section == "containers" and len(columns) >= 2:
        if len(columns[1]) == 12 and re.fullmatch("[a-f0-9]{12}", columns[1]):
            section = "images"
            expected[section].add(" ".join(columns))
        elif len(columns) > 2 and columns[2] in ("Exited", "Up", "Created"):
            expected[section].add(" ".join(columns[:3]))
    elif section == "images" and len(columns) == 2 and columns[0] != "<none>:<none>":
        expected[section].add(" ".join(columns))
    elif section == "networks" and len(columns) >= 4:
        expected[section].add(columns[1])
    elif section == "volumes" and len(columns) == 2:
        expected[section].add(columns[1])
actual = {
    "containers": {" ".join(line.split()[:3]) for line in
                   body("ps", "-a", "--format", "{{.Names}} {{.Image}} {{.Status}}").splitlines()},
    "images": {line for line in body("image", "ls", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}").splitlines()
               if not line.startswith("<none>:<none>")},
    "networks": set(body("network", "ls", "--format", "{{.Name}}").splitlines()),
    "volumes": set(body("volume", "ls", "--format", "{{.Name}}").splitlines()),
}
print("Compared tags and IDs for named images; normalized container status classes.")
for kind in actual:
    print(f"{kind}: preflight={len(expected[kind])} final={len(actual[kind])}")
    print(f"  missing={sorted(expected[kind] - actual[kind])}")
    print(f"  added={sorted(actual[kind] - expected[kind])}")
assert actual == expected
