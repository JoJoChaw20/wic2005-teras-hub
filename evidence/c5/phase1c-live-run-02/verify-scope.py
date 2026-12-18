"""Check the dashboard change boundary and corroborate the run-01 lifecycle journal."""
import json
from pathlib import Path

folder = Path(__file__).parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


before = read(folder / "dashboard-before.json")
after = read(Path("monitoring/grafana/live-dashboards/teras-c5-live.json"))
old_panel = next(panel for panel in before["panels"] if panel["id"] == 3)
new_panel = next(panel for panel in after["panels"] if panel["id"] == 3)
assert old_panel["fieldConfig"]["defaults"] == new_panel["fieldConfig"]["defaults"]
assert new_panel["targets"][0] == old_panel["targets"][0]
assert new_panel["targets"][1]["expr"] == old_panel["targets"][1]["expr"] + " or on() vector(0 / 0)"
new_panel["targets"] = old_panel["targets"]
new_panel["fieldConfig"]["overrides"] = old_panel["fieldConfig"]["overrides"]
assert after == before
print("Only history panel utilization field overrides and missing-series display fallback changed.")

run01 = folder.parent / "phase1c-live-run-01"
previous = read(run01 / "live-managed-state-before.json")
initial = previous
for scenario in ("worker", "listener", "abrupt", "exporter"):
    current = read(run01 / f"live-{scenario}-after-managed-state.json")
    added = set(current["operations"]) - set(previous["operations"])
    assert len(added) == (0 if scenario == "exporter" else 1)
    assert set(previous["operations"]) <= set(current["operations"])
    assert current["fingerprints"] == initial["fingerprints"] and current["endpoints"] == initial["endpoints"]
    label = "startup build " + next(iter(added)) if added else "no new operation"
    print(f"After {scenario}: {label}")
    previous = current
assert read(run01 / "live-final-managed-state.json") == previous
for scenario, starting in (("worker", initial), ("listener", read(run01 / "live-worker-after-managed-state.json"))):
    assert read(run01 / f"live-{scenario}-managed-state.json") == starting
audit = [json.loads(line) for line in (run01 / "live-c4-audit.jsonl").read_text(encoding="utf-8-sig").splitlines()]
assert [event["event"] for event in audit].count("c4_service_started") == 4
assert all(event["event"] in ("c4_service_started", "c4_service_stopped") for event in audit)
print("Three additional operations coincide with deliberate C4 starts. No C4 API apply event was recorded.")
