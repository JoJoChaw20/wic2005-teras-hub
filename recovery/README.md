# C5 automatic recovery

For the live read-only runtime, see [Phase 3 observation-only recovery](PHASE_3.md)
and the [manual demonstration](PHASE_3_RUNBOOK.md).
For the separately enabled built-in lab, see [Phase 4 guarded recovery](PHASE_4.md)
and its [demonstration](PHASE_4_RUNBOOK.md).

Phase 2 implements the OpenFlow recovery case in [ADR-005](../docs/adr/ADR-005.md). The only eligible repair adds IPv4 rule **10**, which allows A1 to reach A2 on TCP 8080. Rule **11**, the approved reply rule, must already be present and healthy. A missing or modified reply rule, IPv6 rule, or any other unexpected policy difference blocks recovery.

## Workflow

1. The monitoring reader checks the Phase 1 scrape and independently timestamped ICMP and TCP results for a single source and target. ICMP must report Up and TCP must report a definite Down. The engine also requires healthy C4 readback, OpenFlow mode, TCP 8081 blocked, and tenant isolation confirmed.
2. The detector compares the ordered, normalized A1 policy with the approved intent baseline. It requires the entire policy to match except for rule 10. The remaining managed policy and topology must be attested clean by C4. A TCP failure with intact policy is refused.
3. The safeguards require three distinct failed TCP probe observations, at least two seconds apart, for the same revision. The simulator records a sequence number, completion timestamp and result for every generated observation. The engine rejects gaps, duplicate or reordered timestamps, future observations and missing history. A success in that history breaks the streak even if the engine did not poll while it was current.
4. The executor asks C4 to check and plan the exact single-rule addition. After preparation and durable attempt admission, it rechecks monitoring and its history, policy revision, exact plan and writer claim. It rereads the maintenance and experiment switches and checks freshness again before submitting apply. A known cancellation is recorded as a refusal and does not consume an attempt.
5. The verifier reads TCP 8080 through the configured monitoring reader. The sample must belong to the approved A1-to-A2 probe and postdate apply. C4 supplies an operation ID and separate source, context and time for policy readback, TCP 8081 blocking and tenant isolation. Each observation must be fresh, postdate apply and match the expected context. Policy must match the complete baseline, including rules 10 and 11 and IPv6.
6. Unexpected policy drift on initial readback or pre-apply revalidation latches recovery off. The same latch protects against failed or ambiguous apply and verification. An interrupted process leaves its writer claim in place. Removing drift, seeing healthy monitoring or restarting the engine cannot clear these conditions.

The [monitoring reader](monitoring.py) supplies observations, the [detector](detector.py) checks eligibility, and [safeguards](safeguards.py) enforce timing and modes. The [executor](executor.py) coordinates the [C4 adapter](c4_adapter.py) and [verifier](verifier.py). The [journal](journal.py) owns durable state, while [audit.py](audit.py) handles local logs and the loopback webhook. [Data models](models.py) define the evidence and plan contracts.

Phase 1 exposes the latest probe result and its completion timestamp. Prometheus can retain scraped results, but a range query cannot recover probe outcomes overwritten between scrapes. The Phase 1 reader therefore supplies no complete history and cannot qualify automatic recovery. That requires a trusted, gap-detectable stream of individual probe outcomes from the approved source. [Prometheus query basics](https://prometheus.io/docs/prometheus/latest/querying/basics/)

## Run the tests and simulated recovery

The Phase 2C `ProtectedC4` adapter supports coherent readback, a single bounded
submission and lookup by correlation ID after an unknown transport outcome.
The simulator still uses its own adapter and journal. The scheduler does not
call the protected live API. See the [protected contract](../automation/PHASE_2BC.md)
for the revision, traffic evidence and deadline requirements.

From the repository root with Python 3.12 or later:

```sh
python -m pip install -r recovery/requirements.txt
python -m unittest discover -s recovery/tests -v
python -m recovery demo
python -m recovery demo --fail-verification
```

The success case checks at simulated times 0, 2 and 4 seconds. It prints two waiting decisions before recovering. The `--fail-verification` run records an alert and exits with status 1. Invoking `demo` without a directory explicitly starts a new disposable simulation and prints its path and journal ID.

Use `--config PATH` to load a copy of [recovery.json](config/recovery.json). Use `--modes PATH` with a copy of [modes.json](config/modes.json). Operators must set the maintenance switch before a maintenance window starts and the experiment switch before running C3 measurements. The engine reads the switches again before apply. A missing or malformed modes file refuses recovery.

## Provisioning, restart and reconciliation

For a named simulated run, provision once. Copy the printed journal ID and use it on startup and status checks.

```sh
python -m recovery provision --directory .cache/c5-named
python -m recovery demo --directory .cache/c5-named --journal-id ID
python -m recovery status --directory .cache/c5-named --journal-id ID
```

Startup opens the existing database in read/write mode with creation disabled. It checks database integrity, schema version, file identity, journal ID, environment and scope. Preserve the original database and its separately recorded ID. A copied, replaced or missing file fails closed. Provisioning refuses to overwrite a journal. The journal grants one writer, enforces a 60-second cooldown and counts at most two attempts in ten minutes. These limits apply across processes sharing the same database. A database administrator who can edit or roll back the original file remains outside this guarantee.

For a **completed simulated halt**, stop the simulator, inspect the journal status and audit records, and confirm the fault has been reconciled. Use the exact halt ID from `status`.

```sh
python -m recovery reconcile --directory .cache/c5-named --journal-id ID --halt-id HALT_ID --confirm-simulation-reconciled
```

Reconciliation records the halt ID and timestamp in a durable event and retains attempt history and pending alerts. It refuses a wrong halt ID or unresolved writer claim. Preserve an interrupted journal for investigation. This stage provides no command to clear an unresolved claim or reconcile a live change. Live reconciliation will require authoritative C4 operation state and device readback.

## Audit and alerts

- `audit.jsonl` records decisions, reason codes, exact-plan confirmation, apply acknowledgement and post-change outcomes. Each entry has a UTC timestamp, operation identifier and environment.
- `alerts.jsonl` records failed or ambiguous operations and unsafe observation or policy states. Entries contain fixed event and reason codes. Raw adapter exceptions, credentials, policies and webhook bodies are excluded.
- The journal commits the terminal status, reason and pending alert in the same transaction as the halt and claim update. This survives an audit append or notification delivery error. Startup reports the previous claim, halt and pending alerts and retries delivery. A successful delivery marks the alert delivered. A crash after delivery but before acknowledgement can duplicate an alert, so correlate on the operation ID.

Start the standalone webhook receiver in one terminal.

```sh
python -m recovery webhook --directory .cache/c5-webhook
```

Send a simulated notification from a second terminal.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:9876/alerts -ContentType application/json -Body '{"status":"firing"}'
```

```sh
curl -i -H 'Content-Type: application/json' -d '{"status":"firing"}' http://127.0.0.1:9876/alerts
```

The receiver accepts Grafana-style `firing` and `resolved` status payloads and appends an alert to the local log. It binds to loopback for the standalone demonstration. Engine-generated alerts are logged directly, even when the webhook receiver is absent. Phase 5 verified provisioned Grafana alert rules and a synthetic resolved notification through the live local receiver. The receiver is notification-only. [Phase 5 monitoring evidence](../evidence/integration/phase5-run-01/grafana.txt)

## Phase 2 integration requirements

**Status:** these requirements were open when Phase 2 was written. [Phase 4 guarded recovery](PHASE_4.md) implemented them for the single approved rule-10 repair in the dedicated lab. Phase 5 rechecked two committed recovery runs: each made one restoration write and passed 17 checks before and 17 after. [Phase 5 acceptance](../evidence/integration/phase5-run-01/acceptance.md) The Phase 2 simulator engine described above still rejects live operation at construction.

- **C2 and monitoring.** Confirm the A1 network namespace and probe identity, A2 IPv4 address, approved scrape path and clocks. Establish complete probe history and independently verify A1-to-A2 TCP 8080 and 8081 behavior and tenant isolation.
- **C4.** Agree on the verified read, check, plan, apply and verify contract. Supply ordered policy readback, observed revision and approved intent identity, along with operation-correlated, individually timestamped evidence. Under its writer lock, C4 must atomically enforce maintenance and experiment admission, revision and intent checks, and single-use approval. It must honor deadlines and provide a way to reconcile a lost acknowledgement against authoritative operation and device state. These guarantees remain unimplemented for live operation. A local recheck leaves a race before a remote write.
- **Deployment.** Provision and protect one durable journal per scope. Verify the live alert delivery path, access controls and operator reconciliation process before enabling recovery.

Simulated policy, mock verification and standalone Docker monitoring do not establish live C2 recovery. Actual policy normalization, topology reachability, isolation verification, change-service behavior and alert delivery still require integration tests.
