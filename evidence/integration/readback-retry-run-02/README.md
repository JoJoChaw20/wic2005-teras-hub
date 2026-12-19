# Fresh readback contention acceptance

Recorded 2026-12-20 from revision `0d6cb08002c689faa0a7cab2446a847870a2f2ef`
using `teras-c3:dev` image ID
`sha256:13e3e90c39b80eecb88c49eff58cfd6642b3efaf1e34110a482109baa0d85a79`.
The run used the maintained [acceptance runner](../../../../tests/phase4_live_acceptance.py)
and the uncommitted retry implementation described by its provenance.

## Results

- 47 C4 unit and HTTP retry tests passed.
- Live role, origin, no-op and used-plan checks passed with no rejected-request writes.
- C4 readback retried 409 `writer_busy` responses and continued safely.
- The authorized rule-10 fault was restored with exactly one protected write.
- Operation `7cffe6963cc74bbaa05e9e8ebc1650ec` ended with verified configuration and traffic.
- Fault-to-verified restoration completed in 22.311 seconds.
- Pre-operation and post-operation namespace controls passed.
- Stopping the monitoring worker refused further mutation and left the write count unchanged.
- The lab exited cleanly and the dedicated container and monitor volume were removed.

## Files

- [Provenance](provenance.json)
- [Role and no-op checks](roles.jsonl)
- [Guarded recovery timeline](guarded-live.jsonl)
- [Redacted C4 audit](audit.jsonl)
- [Lab isolation](isolation.txt)
- [Shutdown result](stop.txt)
- [Lab log](lab-log.txt)
