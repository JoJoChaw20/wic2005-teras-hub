# C3 validation record

## Latest follow-up — 20 December 2026

The current tracked source completed the five-round paired campaign in
[run 05](run-05/README.md): 10 alternating nftables/OpenFlow trials and 2,684
independently checked packet cases. All 18 C3 unit tests and current intent
validation passed. This follow-up revalidated the source after the service
readiness change. The original Phase 5 matrix below records the earlier phase;
run 05 is a separate current-source follow-up.

The run reports the defined fixed-rate HTTP request schedule, ping measurements
and rule-install/admission timings. These are descriptive C3 results. The
whole-stack C1–C6 acceptance is recorded separately.

## Earlier C3 validation history

**Completed paired validation:** [run 04](run-04/README.md) passed five alternating paired rounds on Ubuntu with both nftables and OpenFlow: 10 trials, 2,684 independently checked packet cases, 18 C3 unit tests and the 812-check C2 regression. Captures, counters, measurements, source hashes and the measured recommendation are archived. OpenFlow remains the integrated baseline. Managed C4/C5/C6 deployment is recorded in the [Phase 5 acceptance](../integration/phase5-run-01/acceptance.md) and the [Curveball acceptance](../integration/readback-retry-run-03/README.md). The earlier WSL/kernel details below describe historical diagnostic runs.

Branch `feature/c3-access-control`, working tree based on `80a09e9`. The existing ADR documents, intent, YANG model, C5 recovery and C6 service code were not changed. See the [ADR compatibility table](../../comparison/README.md#how-the-implementation-fits-the-adrs) for boundaries and remaining integration work.

**Latest review, 16 December:** [ADR/implementation review](../../docs/architecture/C3_INTEGRATION_REVIEW.md) and [run 03 console](run-03/run.txt). After refreshing remote `main` (still `80a09e9`), the measurement harness gained fixed experiment MACs/source ports, explicit warm-up/request windows, separated setup/install timers and structured RTT/loss. Run 03 passed the 812-assertion C2 regression and 854 OpenFlow packet cases over seven phases, including idempotency and drift refusal. Its independent archived checks passed. [Manifest](run-03/c3/manifest.json), [raw measurements](run-03/c3/round-01-openflow/measurements.json), [summary](run-03/c3/comparison.md), [source hashes](run-03/source-sha256.json). Fifteen C3 unit tests now pass locally; the console records thirteen at startup, before two additional scheduler tests were added. Older runs remain unchanged and use their original measurement definitions.

```powershell
python -B tests/check_c2_evidence.py evidence/c3/run-03/c2
python -B -m comparison.evidence evidence/c3/run-03/c3 --minimum-rounds 1 --allow-single-backend
```

**Historical run 01:** OpenFlow integration passed on the Windows/WSL host, and the [capability diagnostic](run-01/nft-kernel-check.txt) recorded that its kernel lacked `CONFIG_NF_TABLES_BRIDGE`. Ubuntu run 04 completed the paired comparison; run 05 revalidated it on current source.

## Saved acceptance run

[Console](run-01/run.txt) · [source hashes](run-01/source-sha256.json) · [C3 manifest](run-01/c3/manifest.json) · [OpenFlow results](run-01/c3/round-01-openflow/result.json) · [rendered flows](run-01/c3/round-01-openflow/policy.txt) · [versions](run-01/c3/versions.txt)

| Gate | Observed result |
|---|---|
| Existing C1 examples/fingerprint tests | Passed in the Linux container; same intent SHA-256 `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3` |
| Existing C2 model | Nine tests passed |
| Existing C2 live baseline | Two smoke modes and 812 assertions passed across seven phases; independent checker passed all 67 PCAP files |
| C3 OpenFlow | One diagnostic trial; 120 crafted packet cases per phase, seven phases, 840 independently checked cases and 49 endpoint PCAP files |
| Allowed behavior | Both IP families, A/B service identities, cold ARP/ND, same-tenant/BMS connectivity and 1450-byte inner MTU probes passed |
| Denied behavior | TCP 8081, unlisted UDP, wrong ingress/endpoint addresses, tagged frames, non-atomic fragments, foreign ARP/ND, RA and cross-tenant/BMS delivery checks passed |
| Safe rerun and drift | Identical apply returned no writes; removing logical rule 10 caused admission refusal and left A1 down |
| Outages with C3 active | Link 1, S1 and S2 faults/restorations passed expected fabric convergence plus allowed, blocked and isolation packet checks |

Baseline raw evidence is under [C2 data](run-01/c2/data/); C3 phase captures and marker counts are under `run-01/c3/round-01-openflow/`. The archive rearranges the baseline into the existing C2 checker's standard `c2/data` shape. The console retains original container paths. Images use the read-only checkout at runtime; hashes identify the reviewed source files. No commit or remote push was performed.

Independent validation from the repository root:

```powershell
python -B tests/check_c2_evidence.py evidence/c3/run-01/c2
python -B -m comparison.evidence evidence/c3/run-01/c3 --minimum-rounds 1 --allow-single-backend
```

This archive records a successful OpenFlow integration diagnostic. The [timing table](run-01/c3/comparison.md) describes that single diagnostic; the paired nftables/OpenFlow results and recommendation are in runs 04 and 05.

The component-level checks above are historical development evidence. Current
C3 acceptance is recorded in run 05; managed integration is recorded in the
[Phase 5 acceptance](../integration/phase5-run-01/acceptance.md) and
[Curveball acceptance](../integration/readback-retry-run-03/README.md).

### Follow-up header edge case

[Run 02 console](run-02/run.txt) and [result](run-02/c3/round-01-openflow/result.json) record a targeted OpenFlow run of packet suite 2: 122 cases, adding IPv6 atomic-fragment acceptance in both directions. Its independent PCAP check passed. Run 02 extended packet coverage with unchanged OpenFlow flows; the outage and restoration checks are recorded in runs 01, 04 and 05. The nftables guard was aligned in source to reject nonzero offsets or more-fragments flags while permitting atomic fragments; runs 04 and 05 provide its live Ubuntu validation. A subsequent checked-subprocess hardening change was covered by the tenth unit test; it does not alter generated flow matches/actions.

```powershell
python -B -m comparison.evidence evidence/c3/run-02/c3 --minimum-rounds 1 --allow-single-backend
```

## Reproduction and result scope

Follow [comparison/README.md](../../comparison/README.md). `tests/run_c3_tests.sh /evidence/data openflow` runs C1/C2 regression and the OpenFlow diagnostic. The default `both` mode requires the kernel capability probe and then five alternating paired rounds. Use a new evidence destination every time.

The local kernel is `6.18.58.1-microsoft-standard-WSL2`; it differs from the teammate's earlier recorded 5.15 kernel. OVS `3.3.9-0ubuntu0.24.04.1`, FRR `8.4.4-1.1ubuntu6.8` and Mininet `2.3.0-1.1` match. nftables is `1.0.9-1ubuntu0.2`. Mininet emitted its resource-limit warning. Do not treat process/namespace timing as hardware performance or extrapolate equal load sharing.

The C2 fixture waits for each local listener before making the original remote assertions. `tests/.gitattributes` enforces LF line endings for Windows checkout shell scripts. Neither fix alters network policy or an ADR decision. During C3 development, tests identified nft ND syntax, OVS readback normalization, IPv6 probe-family and tagged-frame capture issues; the saved passing runs include their corrections. Acceptance claims cite the archived, independently checked runs.

Runs 04 and 05 complete the C3 live nftables parity, paired-round and measured-recommendation gates. Managed C4/C5/C6 integration is documented in the [Phase 5 acceptance](../integration/phase5-run-01/acceptance.md) and the [Curveball acceptance](../integration/readback-retry-run-03/README.md). C3 ran in experiment mode with live recovery off and no management listener.

## AI assistance

A coding agent generated and revised the C3 implementation, tests, documentation and this evidence record, and executed the checks above. Team review and the final course-policy declaration remain the student's responsibility. These results do not claim that the student independently authored or manually verified all generated code.
