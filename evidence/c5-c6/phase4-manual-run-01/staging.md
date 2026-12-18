# Phase 4 checkpoint staging

Run from the repository root after reviewing the manual evidence. These commands stage the 26 Phase 4 source, test and documentation files and both evidence directories.

```powershell
git add -- automation/README.md automation/PHASE_2BC.md automation/validate.py `
  automation/c4/__main__.py automation/c4/deadline.py automation/c4/driver.py `
  automation/c4/engine.py automation/c4/guarded_recovery.py automation/c4/protected_recovery.py `
  automation/c4/service.py automation/c4/substrate.py docs/adr/ADR-005.md docs/adr/ADR-006.md `
  monitoring/README.md monitoring/live_history.py monitoring/live_monitor.py monitoring/live_probe.py `
  monitoring/recovery_controls.py monitoring/tests/test_live_history.py `
  recovery/README.md recovery/PHASE_4.md recovery/PHASE_4_RUNBOOK.md recovery/guarded.py `
  recovery/live_observer.py recovery/tests/test_guarded.py recovery/tests/test_live_observer.py `
  evidence/c5-c6/phase4-run-01/ evidence/c5-c6/phase4-manual-run-01/
git diff --cached --check
git diff --cached --name-status
```
