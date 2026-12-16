# C3 validation record — 15 December 2026

**Completed paired validation:** [run 04](run-04/README.md) passed five alternating paired rounds on Ubuntu with both nftables and OpenFlow: 10 trials, 2,684 independently checked packet cases, 18 C3 unit tests and the 812-check C2 regression. Captures, counters, measurements, source hashes and the measured recommendation are archived. OpenFlow remains the integrated baseline. Later C4/C5/C6 managed deployment is pending. The earlier WSL/kernel limitations below describe historical diagnostic runs.

Branch `feature/c3-access-control`, working tree based on `80a09e9`. The existing ADR documents, intent, YANG model, C5 recovery and C6 service code were not changed. See the [ADR compatibility table](../../comparison/README.md#how-the-implementation-fits-the-adrs) for boundaries and remaining integration work.

**Latest review, 16 December:** [ADR/implementation review](../../docs/architecture/C3_INTEGRATION_REVIEW.md) and [run 03 console](run-03/run.txt). After refreshing remote `main` (still `80a09e9`), the measurement harness gained fixed experiment MACs/source ports, explicit warm-up/request windows, separated setup/install timers and structured RTT/loss. Run 03 passed the 812-assertion C2 regression and 854 OpenFlow packet cases over seven phases, including idempotency and drift refusal. Its independent archived checks passed. [Manifest](run-03/c3/manifest.json), [raw measurements](run-03/c3/round-01-openflow/measurements.json), [summary](run-03/c3/comparison.md), [source hashes](run-03/source-sha256.json). Fifteen C3 unit tests now pass locally; the console records thirteen at startup, before two additional scheduler tests were added. Older runs remain unchanged and use their original measurement definitions.

```powershell
python -B tests/check_c2_evidence.py evidence/c3/run-03/c2
python -B -m comparison.evidence evidence/c3/run-03/c3 --minimum-rounds 1 --allow-single-backend
```

**OpenFlow integration passed. The full two-backend C3 comparison is not complete.** The nftables adapter is implemented but its live bridge backend cannot run on this host: the kernel reports `# CONFIG_NF_TABLES_BRIDGE is not set`. [Capability diagnostic](run-01/nft-kernel-check.txt). No fallback firewall was substituted, and no traditional-backend result or performance winner is claimed.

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

The normal C3 checker deliberately rejects this archive without `--allow-single-backend`: it is a successful OpenFlow integration diagnostic, not five balanced paired rounds. The [timing table](run-01/c3/comparison.md) describes this single diagnostic only; it cannot rank nftables versus OpenFlow.

Additional local regression checks passed: ten C3 compiler/contract tests (including C5's existing `FORWARD`/`REPLY` model compatibility and rejection of failed readback commands with empty stdout), 18 monitoring tests, 47 recovery tests, and 22 security tests with one skip because native Windows lacks `yanglint`. The Linux C1 suite passed separately. Initial native C5/C6 runs encountered sandbox temp-file permissions; their approved reruns passed. These suites exercise their existing contracts, not a live C4/C5/C6 end-to-end deployment.

### Follow-up header edge case

[Run 02 console](run-02/run.txt) and [result](run-02/c3/round-01-openflow/result.json) record a targeted OpenFlow run of packet suite 2: 122 cases, adding IPv6 atomic-fragment acceptance in both directions. Its independent PCAP check passed. This run did not repeat outages: the OpenFlow flows were unchanged from run 01; only packet coverage was extended. The nftables guard was aligned in source to reject nonzero offsets or more-fragments flags while permitting atomic fragments, but still requires live validation on a supported kernel. A subsequent checked-subprocess hardening change was covered by the tenth unit test; it does not alter generated flow matches/actions.

```powershell
python -B -m comparison.evidence evidence/c3/run-02/c3 --minimum-rounds 1 --allow-single-backend
```

## Reproduction and limits

Follow [comparison/README.md](../../comparison/README.md). `tests/run_c3_tests.sh /evidence/data openflow` runs C1/C2 regression and the OpenFlow diagnostic. The default `both` mode requires the kernel capability probe and then five alternating paired rounds. Use a new evidence destination every time.

The local kernel is `6.18.58.1-microsoft-standard-WSL2`; it differs from the teammate's earlier recorded 5.15 kernel. OVS `3.3.9-0ubuntu0.24.04.1`, FRR `8.4.4-1.1ubuntu6.8` and Mininet `2.3.0-1.1` match. nftables is `1.0.9-1ubuntu0.2`. Mininet emitted its resource-limit warning. Do not treat process/namespace timing as hardware performance or extrapolate equal load sharing.

An initial C2 run hit a race in its 0.5-second HTTP startup sleep. The fixture now waits for each local listener before making the original remote assertions. Windows checkout shell scripts also needed LF line endings; `tests/.gitattributes` now enforces them. Neither fix alters network policy or an ADR decision. During C3 development, tests caught unsupported new nft ND syntax, an unavailable standalone OVS barrier CLI command, an OVS VLAN-mask readback normalization mismatch, an IPv6 probe-family argument, and a BPF filter that omitted tagged source frames. The saved passing run includes the corrections. Earlier failed runs remain in local `.cache/` and are not counted as passes.

The earlier pending C3 gates (live nftables parity, five balanced paired rounds and measured recommendation) are now satisfied by run 04. C4's live change service and its C5/C6 integration remain separate pending team work. Live recovery was not enabled, and this runner exposes no management listener.

## AI assistance

A coding agent generated and revised the C3 implementation, tests, documentation and this evidence record, and executed the checks above. Team review and the final course-policy declaration remain the student's responsibility. These results do not claim that the student independently authored or manually verified all generated code.
