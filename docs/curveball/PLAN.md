# C7 curveball plan (ADR-007): research service unavailable while the dashboard stays green

Implementation record for the Curveball branch based on `0d6cb08` on `main`.
The 14:00 incident is an example scenario; the isolated lab reproduces the
same misleading dashboard symptom and documents its cause below.

The supplied Step 3 screenshot requires an evidence-based reproduction,
comparison of fixes, repeatable pipeline deployment, collateral checks,
automatic recurrence prevention and reflection. This document and
[ADR-007](../adr/ADR-007.md) track those deliverables.

## 1. Question and current design

The question is whether a green display with an advancing clock establishes enough evidence to authorize automatic repair. It does not by itself. We must establish which service was measured, whether a new request completed, whether its result reached the dashboard, and whether the observed fault matches an approved repair.

| Existing element | Finding from the source | Consequence for this incident |
|---|---|---|
| C2 research overlay | B1 and B2 use VLAN 20 / VNI 200. Start-up uses VLAN 10 / VNI 100. Both deliberately share IPv4 and IPv6 addresses. | `10.3.1.20:8080` alone cannot identify the affected service. The source namespace, tenant and expected response body matter. |
| Continuous C5 probes | [`live_probe.py`](../../monitoring/live_probe.py) labels and executes A1-to-A2 probes only. | Fresh start-up observations do not establish research B1-to-B2 availability. |
| Dashboard | The [current dashboard](../../monitoring/grafana/live-dashboards/teras-c5-live.json) explicitly says Start-up tenant / A1 to A2, refreshes every five seconds, and has static recovery-disabled text. | Its scope is narrower than the overall Network Operations title. Browser refresh and static copy are not measurements of research availability or actual recovery admission. |
| Monitor health | [`live_monitor.py`](../../monitoring/live_monitor.py) owns eight A2/B2 listeners and detects an exited listener. | Killing an owned B2 listener is expected to invalidate monitoring. It is not a clean test of a silently missed research-path outage. A live process also does not prove a reachable service. |
| Existing freshness controls | History has sequence/generation validation and a 20-second age boundary. Recovery's sample-age limit is 15 seconds. | Preserve these protections. Test them; do not assume the original incident was stale data. |
| C4/C5 repair | The only approved operation restores A1's missing IPv4 forward rule 10. Guarded controls independently check B1-to-B2 before mutation. | Research service failure is outside this repair's scope. Research safety-control failure must prevent an unrelated rule restoration. |

The lab-confirmed cause of the reproduced green symptom is the monitoring
coverage gap: the existing continuous series represents A1 → A2 only, so fresh
startup success says nothing about B1 → B2. The 14:00 time is illustrative and need not be reproduced exactly.

## 2. Reproduce and collect an aligned timeline

Use one disposable, labeled, network-none Docker lab, a read-only source mount, its own monitor storage, and a dedicated Grafana/Prometheus project. Retain the existing committed evidence. Save new outputs under `evidence/curveball/run-01/` only after reviewing them for credentials.

1. Record the Git revision, image/package versions, lab generation, worker generation, topology and dashboard/query definitions. Start with repair admission disabled.
2. Establish about 30 seconds of baseline. From **B1**, make actual HTTP requests to B2 on TCP 8080 over IPv4 and IPv6. Require HTTP 200 and body `b2`. In parallel, request A2 from **A1**, requiring body `a2`.
3. Keep the dashboard open. Inject one precisely scoped, reversible research service-path fault: drop ingress TCP 8080 traffic on B2's tenant-facing interface, for both families, inside B2's namespace. Keep its listeners and the monitoring processes alive. Count this harness fault separately from C4 writes. Do not edit shared intent, stop the whole lab, or remove rule 10.
4. Hold the outage for 360 seconds to match the scenario, collecting real request results, monitor snapshots, Prometheus responses, dashboard state and observer decisions throughout. Log actual times as well as offsets from fault injection; do not change the host clock or relabel real timestamps as 14:00.
5. Remove only the injected fault. Continue capture for at least 60 seconds and verify that B1 receives `b2` again on both families. Confirm C4's managed fingerprint is unchanged and no automatic network repair occurred.

If the baseline does not reproduce the apparent green state, retain that result and identify which current control detected it. Do not alter the display to manufacture the lecturer's symptom.

Use a separate request recorder from the application namespaces as the user's ground truth. It must not read its answers from the monitor snapshot.

| Evidence stream | Record throughout the experiment |
|---|---|
| User experience | Source namespace, tenant, destination, family, port, request start/end, exit status, HTTP status, response body identity and duration |
| Producer observations | Probe identity, individual sequence number, lab/worker generations, outcome, start/end and monotonic age; note explicitly when no research observation exists |
| Collection and display | Exporter scrape health, history validity, producer completion time, raw current Prometheus values with labels, displayed panel value and dashboard capture time |
| Repair decision | Actual admission state, decision/reason, readback fingerprints, qualifying evidence, operation ID if any, and managed write counter before/after |
| Fault lifecycle | Exactly targeted namespace/interface/port/families, injection/removal timestamps and cleanup receipt |

For six minutes, the existing 96-entry ring cannot be assumed to retain the whole incident. Persist each new observation to the run's append-only timeline while the lab is running, including continuity checks. Do not reconstruct all probe outcomes from occasional Prometheus scrapes.

## 3. Distinguish unchanged health from missed failure

A healthy service can keep the numerical value `1` unchanged. Evidence of new work comes from advancing per-probe sequences and producer completion times, fresh successful HTTP responses identifying the correct endpoint, and continuous history for the correct tenant.

A dashboard timestamp or a new Prometheus scrape can advance even when the underlying successful observation is old. Conversely, every timestamp can be fresh while the wrong tenant is being measured. Capture these as distinct cases:

| Test | Expected interpretation and required behavior |
|---|---|
| Same successful value, genuinely new B1-to-B2 requests | Research healthy only with fresh, correctly identified B2 evidence. No repair. |
| B2 TCP 8080 unreachable, A2 healthy | Research degraded. A1/A2 may remain green within their labeled scope. No rule-10 repair. |
| Old successful snapshot repeatedly scraped | Monitoring unknown/stale once its observation expires. An advancing scrape/dashboard time must not renew it. No repair. |
| Research metrics missing while start-up metrics remain | Research coverage unavailable, never healthy by default. No repair based on missing evidence. |
| Response identifies A2 when B2 is expected | Wrong tenant/endpoint evidence. Reject the result and refuse repair. |
| Exact missing rule 10, trusted fresh A1 failure streak, all independent controls pass | Existing guarded repair can run under its current limits; verify one restoration write and the before/after controls. |
| Exact missing rule 10 plus the research outage | Research pre-operation controls fail. No restoration write. Test in a separate controlled lab after read-only reproduction. |

The present scheduler may report `healthy` for its A1 scope during a research-only outage. That must be recorded as a scoped decision, not described as a finding that all tenant services are healthy. Exact observed reason codes belong in the results, not predetermined claims.

## 4. Compare fixes and choose one

| Alternative | Benefit | Limitation / decision |
|---|---|---|
| **A. Tenant-specific TCP checks with freshness/history** | Closes the wrong-tenant coverage gap and detects a closed port. | Does not prove a working HTTP application or expected service identity. Not selected. |
| **B. Tenant-specific HTTP checks with expected identity, freshness/history and TCP diagnostics** | Verifies the application from B1, identifies B2, preserves per-family transport diagnostics and distinguishes stale/missing evidence. | Selected; implementation and deployment regression must prove both the live dashboard and repair interlock. |

Recommended implementation:

- Add continuous B1-to-B2 IPv4/IPv6 HTTP 8080 observations requiring status 200 and identity `b2`. Bind the worker to B1's namespace. Validate an explicit service inventory against the existing C1 attachment/tenant mapping; do not identify tenants by IP alone.
- Keep the accepted A1 recovery stream's ordering and protocol stable. A separate, validated research stream is a practical first implementation. If instead generalizing the shared stream, update every fixed sequence, schema and history assertion together and reaccept the existing guarded-recovery contract.
- Preserve per-stream sequence, generation, producer completion time and continuity checks. Re-reading an old success must not assign it a fresh producer timestamp.
- Display separate tenant/service/family states: healthy, degraded and unknown/unmonitored. Show producer observation age and last successful application request separately from dashboard refresh time. Missing expected services and stale data cannot render green.
- Scope dashboard and alert queries to the expected tenant/source/target/family. Review broad `max(...)` expressions before adding another tenant; one tenant's success must not substitute for the other's result. Test absent series as well as a reported failure.
- Show actual recovery admission and its approved scope from authoritative state, or label it unavailable. Replace the existing static recovery-disabled claim if presenting runtime admission.
- Preserve C4 as the only automatic network writer, exact rule-10 authorization, three distinct eligible failures, freshness checks, independent research/IPv6/isolation controls, cooldown and attempt limits. Do not add a B2 restart or general policy reapply as an automatic response to this curveball.

## 5. Automate the fix and prevention check

Create a repeatable curveball runner that validates configuration, builds/deploys the revised monitoring in an isolated lab, runs baseline/fault/stale/missing/wrong-identity cases, checks decisions and writes, and cleans up its own resources. Run it against the pre-fix and post-fix revisions with identical fault conditions.

C4 currently configures the network, not monitoring application deployment. Use the normal C4 build/readback/verification for the fabric and an explicitly scripted monitoring deployment step. Do not claim that a Compose deployment went through an API C4 does not provide. Confirm any stricter Step 3 automation wording when the official instructions are available.

Acceptance gates:

1. Research baseline succeeds as B2 over both families; start-up remains independently identified as A2.
2. Research outage becomes degraded, or unknown if its monitoring fails, within a declared and measured detection budget. Set the initial target at 30 seconds and check that actual probe scheduling, freshness, scrape and alert delays support it. Report detection and alert delivery separately.
3. A repeated old success, missing research series or incorrect identity cannot produce research healthy or authorize a change. Preserve the current 20-second history and 15-second recovery limits unless a reviewed design change justifies otherwise.
4. Research-only failure, intact policy and stale evidence each cause zero automatic network writes. A separate combined-fault test proves research safety failure blocks a rule-10 candidate.
5. The approved positive rule-10 recovery still works in a separate healthy-research lab with exactly one restoration write and all independent controls passing.
6. The monitoring fix has a repeatable deploy/run path, a second run is safe, evidence is retained on failure, cleanup removes only owned resources, and baseline C1-C6 regressions pass.

## 6. Report, evidence and team allocation

## Implementation progress and evidence

- **Pre-fix baseline: passed.** The isolated reproduction in
  [`run-01-baseline-04`](../../evidence/curveball/run-01-baseline-04/README.md)
  held the B2 TCP 8080 ingress fault for 360 seconds and recorded 73
  five-second samples. Both B1 → B2 families timed out while fresh A1 → A2
  startup observations remained successful. The old research series was
  absent, the old exporter-to-dashboard startup projection remained 1, C4
  managed writes remained unchanged, and both tenants recovered after fault
  removal.
- **Implementation complete.** A separate generation-bound research
  observer, tenant-scoped Prometheus metrics, Down/Unknown alert rules,
  dashboard panels, and guarded C4/C5 refusal checks have been added without
  changing the C1–C6 intent or topology.
- **Focused tests: passed.** Linux probe lifecycle/exporter tests and C4/recovery
  observer tests passed in the documented container images. The live Grafana
  stack regression passed for Up, Down, stale Unknown and notifications. The
  combined exact-rule-10 plus research-outage acceptance passed: C4 refused
  without writes while research was Down, then made one verified repair after
  recovery.
- **Integrated live Grafana acceptance: passed.** In
  [`run-11-live-grafana`](../../evidence/curveball/run-11-live-grafana/README.md),
  the deployed Grafana/Prometheus stack read a real C4 research observation
  volume. Both address families were Up, both reported Down after the isolated
  B2 fault, both returned Up after rollback, and stopping only the research
  worker caused stale/missing observations and Unknown. The per-family Down
  samples were timestamped about 8 seconds after injection; the Grafana Down
  alert was observed active by 53 seconds. Unknown/stale collector status was
  recorded about 4 seconds after stopping the worker, and its alert was
  observed active by about 55 seconds. Alert timing is not conflated with
  observation timing.
- **14:00 is an example scenario.** The lab proves the reproduced
  coverage gap and the corrected behavior. The integrated acceptance uses live Prometheus queries and
  Alertmanager state through Grafana's authenticated API.
- **Combined-run repeatability: demonstrated twice.** The maintained
  [`scripts/run-curveball-acceptance.ps1`](../../scripts/run-curveball-acceptance.ps1)
  now connects a live C4 observation volume through the deployed exporter,
  Prometheus and Grafana. The full Up, B2-only Down, Down alert, restored Up,
  and missing-observation Unknown/alert sequence passed twice in
  [automated run 12](../../evidence/curveball/run-12-automated/README.md).
  The two successful runs demonstrate a successful rerun in the isolated lab.
- **Scope boundary.** The baseline projection is derived from the validated
  pre-change exporter snapshot and its existing Grafana query. The post-change
  dashboard was provisioned and its real C4-fed series and Down/Unknown alerts
  were verified directly.

Produce `commands.md`, environment/source records, an aligned `timeline.jsonl` and CSV, raw request results, snapshots/metric queries, before/during/after dashboard captures, decision logs, operation/write records, cleanup receipts and a short `analysis.md`. Compare pre-fix and post-fix behavior without rewriting earlier evidence. Add a curveball ADR or an explicit ADR-005 addendum explaining the selected alternative and the safety boundary.

Suggested team ownership, following the existing allocation:

- Chaw Yen Hua (C5/C6): research monitoring, freshness/coverage display, alerts and refusal evidence.
- Sim Jing Jia (C2): namespace/VLAN/VNI verification and isolated research fault/rollback.
- Yap Zhe Cheng (C1/C4): checked service identity mapping, automated runner/deployment and C4 admission/write witnesses.
- Cheong Li Hua (C3): independent HTTP ground truth, comparable before/after measurement, isolation and policy regression review.

The operations answer must be supported by the operation ledger and write witness: green alone did not justify a repair. A research outage is outside the approved A1 rule-10 operation. Missing or untrustworthy evidence requires refusal and investigation. Use the original incident records for event-specific findings about 14:00; this lab validates the reproduced failure mode and repair boundary.
