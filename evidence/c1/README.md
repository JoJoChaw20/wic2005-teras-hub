# C1 Evidence

| File | How it is produced | What it shows |
|---|---|---|
| `tests.txt` | `sh tests/run_c1_tests.sh` | The real intent is accepted; every bad example is rejected by its YANG rule or preflight check. |
| `pyang.txt` | `pyang --strict yang/teras-hub.yang && pyang -f tree yang/teras-hub.yang` | The model is clean, and its tree. |
| `valid.txt` | `python3 automation/validate.py intent/teras-hub.yaml` | The real intent passes, with its fingerprint (SHA-256 of canonical JSON). |

All output comes from our own runs in the course container. C4's
[representative invalid-intent API check](../c4/run-02/data/demo/steps/02-invalid-intent.json)
and [acceptance record](../c4/README.md) show an invalid request rejected
without writes and the observed configuration unchanged.
