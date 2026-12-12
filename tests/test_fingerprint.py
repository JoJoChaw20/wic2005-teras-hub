#!/usr/bin/env python3
"""C1 fingerprint tests (ADR-001): comments, spacing and key order must not change the
fingerprint; any change to the data, including the order of policy rules, must change it."""
import pathlib
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "automation"))
from validate import validate  # noqa: E402

GOOD = ROOT / "intent" / "teras-hub.yaml"
text = GOOD.read_text()
data = yaml.safe_load(text)


def fp(content):
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        f.write(content)
    ok, msg, digest = validate(f.name)
    pathlib.Path(f.name).unlink()
    if not ok:
        raise SystemExit(f"variant unexpectedly invalid: {msg}")
    return digest


def reversed_keys(x):
    if isinstance(x, dict):
        return {k: reversed_keys(x[k]) for k in reversed(list(x))}
    if isinstance(x, list):
        return [reversed_keys(i) for i in x]
    return x


base = fp(text)
cases = [
    ("extra comment and blank lines", fp("# a new comment\n\n" + text + "\n# end\n"), True),
    ("every mapping's keys in reverse order", fp(yaml.safe_dump(reversed_keys(data), sort_keys=False)), True),
]
swapped = yaml.safe_load(text)
rules = swapped["policy"]["rules"]
rules[0], rules[1] = rules[1], rules[0]
cases.append(("first two policy rules swapped", fp(yaml.safe_dump(swapped, sort_keys=False)), False))
changed = yaml.safe_load(text)
changed["attachments"][0]["ipv4"] = "10.3.1.11"
cases.append(("one endpoint address changed", fp(yaml.safe_dump(changed, sort_keys=False)), False))

fail = 0
for name, digest, same in cases:
    ok = (digest == base) == same
    fail |= not ok
    print(f"{'ok' if ok else 'WRONG':5} fingerprint {'same' if same else 'differs'}: {name}")
print("Fingerprint tests behaved as expected." if not fail else "Fingerprint tests did NOT behave as expected.")
sys.exit(fail)
