# Lecturer demonstration · Teras Hub

Use Windows PowerShell from the repository root, with Docker Desktop running Linux containers and the lab images available or buildable. Keep the original PowerShell session for the named lab, Compose project and cleanup. Prepare the images and allow the lab, Grafana and first scrape to become ready before the demonstration. The recorded guarded recovery took approximately **22–26 seconds** from fault to verified result, including about **5–6 seconds** inside the protected operation. These measurements exclude image build and service startup.

## 1. Start the dedicated lab and explain the design

Use the [Phase 4 startup block](../recovery/PHASE_4_RUNBOOK.md#manual-guarded-recovery-demonstration) exactly as written. It builds the two lab images, creates one labeled snapshot volume, and starts the C4 lab with network none, a private PID namespace and a read-only checkout. Wait for the C4 loopback listener. Press Ctrl+C to leave the log view while the lab keeps running.

Show the [architecture diagram](architecture/ARCHITECTURE_OVERVIEW.md), [approved intent](../intent/teras-hub.yaml), and [Phase 5 authorization results](../evidence/integration/phase5-run-01/live-checks.jsonl). The recorded invalid intent, unauthorized request and stale-plan checks caused zero managed writes. Avoid issuing an operator mutation for the demonstration.

```powershell
$demo = @('exec',$lab,'python3','-B',"$harness/demo.py")
docker @demo status
```

Expect `scope=in_sync` and `admission_enabled=false`. The fresh monitored observations show A2 on TCP 8080 and the expected TCP 8081 denial.

## 2. Open monitoring

Use the [Grafana startup block](../recovery/PHASE_3_RUNBOOK.md#optional-existing-grafana-dashboard) with the current Phase 4 project and volume. It builds their common monitoring image once and starts Compose without a concurrent rebuild. Open **http://127.0.0.1:3300**, sign in as **teras-admin** with the generated password, and select **Teras Hub | Network Operations**.

Show IPv4/IPv6 RTT, available TCP 8080, expected TCP 8081 denial, verified A2 and valid history. The fixed header is dashboard copy. Show actual admission with `docker @demo status`. If the password path is stale, return to the PowerShell window used to start this project and check its mounted password path. Keep the password out of the recording.

## 3. Demonstrate guarded recovery once

In the lab terminal:

```powershell
docker @demo enable
docker @demo status
$lab
```

Confirm `admission_enabled=true` before continuing. In a second terminal, enter the printed dedicated lab name and start the unprivileged scheduler:

```powershell
$demoLabName = Read-Host 'Dedicated Phase 4 lab name'
docker exec -it $demoLabName setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all python3 -B -m recovery.guarded --enable-guarded-recovery --token-file /tmp/teras-phase3-reader/recovery --state-directory /tmp/teras-phase4-scheduler
```

Wait for a healthy decision with zero eligible failures. In the lab terminal, run the approved helper once:

```powershell
docker @demo fault
```

Expect three distinct eligible failures, a protected submission with a correlation ID, and a `verified` operation with one restoration write. The local decision label `verification_evidence_unavailable` can precede submission; the guarded scheduler requires independently ready C4 evidence, and C4 rechecks it before dispatch. The dashboard refreshes on the scrape cadence, so use operation timestamps for timing.

```powershell
docker @demo operations
docker @demo status
docker @demo disable
```

Show the exact rule-10 and rule-11 readback, the 17 pre-operation and 17 post-operation controls, preserved A2/B2 identity and denial checks, and `admission_enabled=false` after disabling.

## 4. Stop safely and clean up

If state is stale, unavailable or uncertain, or the scheduler halts, stop the fault sequence. Inspect the recorded operation with `docker @demo operations` and keep the original correlation ID. Do not inject another fault or manually change policy during the demo. If Grafana ports or credentials block the presentation, switch to the backup evidence instead of starting an unrelated stack.

Stop the scheduler with Ctrl+C. Then run the [scoped Phase 4 cleanup block](../recovery/PHASE_4_RUNBOOK.md#manual-guarded-recovery-demonstration) in the original terminal. It removes only this project's Compose resources, lab, snapshot volume, image tags and password file. Missing-resource messages are expected when the same cleanup has already completed.

**Backup evidence:** [restored Grafana screenshot](../evidence/c5-c6/phase4-manual-run-01/grafana-restored.png), [manual scheduler decisions](../evidence/c5-c6/phase4-manual-run-01/manual-scheduler.jsonl), [verified operation](../evidence/c5-c6/phase4-manual-run-01/operations.json) and [Phase 5 acceptance](../evidence/integration/phase5-run-01/acceptance.md).

**Curveball backup evidence:** [pre-fix green dashboard](../evidence/curveball/run-01-baseline-04/README.md), [live Grafana Up/Down/Unknown](../evidence/curveball/run-11-live-grafana/README.md), [C4 refusal then repair](../evidence/integration/readback-retry-run-03/README.md) and [ADR-007](adr/ADR-007.md).
