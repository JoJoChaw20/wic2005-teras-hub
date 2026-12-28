# Final verification — 28 December 2026

These runs used the code at `91a6cc7`, the final `main` after PR #15. They ran on Windows 11 with Docker Desktop 28.0.1 in Linux-container mode, using the `teras-c3:dev` lab image (`sha256:c168a1e7…`). All runs used `--network none` lab containers and generated their own temporary credentials, which were deleted afterwards.

## One-command rebuild (`rebuild/`)

Command: `pwsh -NoProfile -File scripts/rebuild.ps1`

| Result | Value |
|---|---|
| Outcome | `PASS rebuild: 85 changes, 125 writes, second plan empty` ([run.txt](rebuild/run.txt)) |
| Planned changes / writes | 85 / 125 ([summary.json](rebuild/summary.json), [plan-1.json](rebuild/plan-1.json)) |
| Second plan | 0 changes ([plan-2.json](rebuild/plan-2.json)) |
| Intent fingerprint | `ab9c0a02…84a3` |
| Observed fingerprint | `5cbb108a…2420`, the same end state as the earlier [C4 runs](../c4/README.md) |
| Traffic | 20 same-tenant connectivity directions (IPv4 and IPv6) and 122 C3 packet cases passed ([summary.json](rebuild/summary.json)) |

The earlier C4 runs planned 107 changes and 147 writes. The difference is exactly 22 kernel `sysctl` settings (IP forwarding and `rp_filter`). This lab's kernel already held them at their intended values, so C4 had nothing to change for them. C4 still reads and checks all 22, and [state.json](rebuild/state.json) shows them in sync. Every other change type matches the earlier runs one for one, and the end-state fingerprint is identical.

## Guarded recovery check (`guarded-recovery/`)

Command: `pwsh -NoProfile -File scripts/check-integration.ps1 -Image teras-c3:dev`

- **Outcome:** `PASS role checks, one-write restoration, fingerprints and worker-failure refusal`.
- **Repair:** the approved rule-10 fault was injected once. C5 submitted one protected operation, and C4 restored `restore_ipv4_forward_rule_10` with `writes: 1` and status `verified`. All 17 checks passed before and all 17 after ([guarded-live.jsonl](guarded-recovery/guarded-live.jsonl)).
- **Refusal:** after the monitoring worker failed, recovery was refused. Rejected role and origin requests made 0 writes: the write count stayed at 125 before and after ([roles.jsonl](guarded-recovery/roles.jsonl), [audit.jsonl](guarded-recovery/audit.jsonl)).
- **Isolation and shutdown:** the lab ran with no network and stopped cleanly ([isolation.txt](guarded-recovery/isolation.txt), [stop.txt](guarded-recovery/stop.txt)).

## Curveball acceptance

The automated curveball acceptance passed on the same code: [run 12, attempt 03](../curveball/run-12-automated/README.md). The [run 13 screenshots](../curveball/run-13-screenshots/README.md) show the dashboard in each state.
