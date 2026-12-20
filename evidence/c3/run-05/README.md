# C3 current-source paired campaign — 20 December 2026

**Result: PASS.** This follow-up ran the current tracked source revision
`c98938a` on the prepared Ubuntu VM. The complete raw output and independent
validation are in [`run`](run/).

## What ran

- The 18 C3 unit tests passed.
- The approved intent passed YANG and semantic validation with fingerprint
  `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3`.
- The runner completed five alternating paired rounds: 10 trials total,
  five nftables and five OpenFlow. Every trial passed.
- The packet checker independently validated 2,684 cases. This includes the
  baseline cases for all trials and the first-round link and spine
  outage/restoration checks for both backends.
- Identical reapply was a no-op, policy drift was refused, and A1 remained
  gated on drift. The manifest records `live_recovery: false`.

The VM ran Ubuntu kernel `6.8.0-155-generic` with the recorded C3 image and
package versions in [`provenance.txt`](run/provenance.txt) and
[`versions.txt`](run/data/versions.txt). Mininet reported a resource-limit
warning. The measurements characterize the recorded Ubuntu VM and configured
workload.

Performance results cover the defined fixed-request HTTP schedule, ping
measurements, and rule-install/admission timings on the recorded VM.

## Evidence

- [`manifest.json`](run/data/manifest.json): backend order, trial results,
  fault setting and recovery mode.
- [`comparison.md`](run/data/comparison.md) and
  [`comparison.csv`](run/data/comparison.csv): measured spread and raw
  comparison data.
- [`runner.log`](run/runner.log): actual campaign output.
- [`evidence-check.log`](run/evidence-check.log): independent packet evidence
  validation.
- [`c3-unit-tests.txt`](run/c3-unit-tests.txt) and
  [`intent-validation.txt`](run/intent-validation.txt): pre-run checks.

Two earlier setup attempts are retained separately in
[`setup-attempt-01`](setup-attempt-01/) and
[`setup-attempt-02`](setup-attempt-02/). They stopped before any lab trial:
the first source bundle omitted `overlays`, and the second omitted the YANG
schema. Only the successful `run/` directory is acceptance evidence.

## Reproduction

Run on the prepared Ubuntu VM with the current source snapshot and an empty
evidence directory:

```sh
docker run --rm --pull=never --network none --privileged \
  -v /home/c3/lab/project-run05-c98938a:/lab:ro \
  -v /home/c3/lab/evidence-c3-run05-c98938a-attempt03:/evidence \
  -w /lab teras-c3:dev python3 -m comparison.run \
  --backend both --evidence /evidence/data --rounds 5 --samples 10 --faults
```

Then validate the saved packet evidence:

```sh
python3 -B -m comparison.evidence /home/c3/lab/evidence-c3-run05-c98938a-attempt03/data
```

The run used the existing five-round C3 comparison and its defined measurement
set.
