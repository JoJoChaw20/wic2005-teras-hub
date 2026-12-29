# Teras Hub Group 2 lecturer demonstration

Present the slides first, then use the suggested 3–5 minute demonstration below. Adjust the timing to the official presentation slot. Allow separate time for setup and rehearsal.

## A. Prepare before the presentation

Use an up-to-date checkout of merged `main` (guide verified against `30b798c`). Run from its repository root in Windows PowerShell with PowerShell 7 (`pwsh`), Git, Docker Desktop in Linux-container mode, Docker Compose v2 and a browser. Use the privileged lab only with approval and only for this isolated demonstration. Keep **Terminal A** open from startup through cleanup. **Terminal B** is for the guarded scheduler. The **browser** is for Grafana.

Prepare slides on C1 validated intent, C2 OSPF/ECMP and separate tenant overlays, C3 access-control comparison, C4 plan/apply/readback/verify, C5 monitoring and guarded repair, C6 management roles, and C7 research coverage and repair gating. Explain why A2 and B2 can use the same addresses and why the source namespace and returned identity matter. Pre-open the architecture, baseline, screenshots, combined-fault log and security evidence. Keep password prompts, clipboard contents, authentication headers and token files off the projector and out of recordings. [Architecture](architecture/ARCHITECTURE_OVERVIEW.md) · [C5](adr/ADR-005.md) · [C6](adr/ADR-006.md) · [C7](adr/ADR-007.md) · [Evidence index](../evidence/curveball/README.md)

### Terminal A · Start the persistent lab

The run ID scopes the Compose project, lab container, observation volume, image tags and secret directory. The lab uses Docker network mode `none`, a private PID namespace and a read-only checkout mount. The bootstrap starts C4 and monitoring with recovery admission disabled. [Phase 4 runbook](../recovery/PHASE_4_RUNBOOK.md)

```powershell
git rev-parse --short HEAD
docker info --format '{{.OSType}}'
docker compose version

$run = [guid]::NewGuid().ToString('N').Substring(0, 10)
$project = "teras-phase4-$run"
$lab = "$project-lab"
$volume = "$project-monitor"
$c2 = "teras-c2:phase4-$run"
$c3 = "teras-c3:phase4-$run"
$harness = '/lab/evidence/c5-c6/phase4-run-01'
docker build -f topology/Dockerfile -t $c2 topology
if ($LASTEXITCODE) { throw 'C2 image build failed' }
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $c3 comparison
if ($LASTEXITCODE) { throw 'C3 image build failed' }
docker volume create --label "org.teras-hub.acceptance=$volume" $volume
if ($LASTEXITCODE) { throw 'Volume creation failed' }
docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 $c3 -B "$harness/bootstrap.py"
if ($LASTEXITCODE) { throw 'Lab startup failed' }
docker inspect --format 'Network={{.HostConfig.NetworkMode}} PID={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}}' $lab
docker logs --follow $lab
```

Expect Docker OS `linux`, lab network `none`, and no published lab ports. Wait for the C4 loopback listener, then press Ctrl+C to leave the log view.

### Terminal A · Deploy current monitoring

Use a free port for Grafana (3300 below). The deployment script uses the existing observation volume, a run-specific exporter image and the Grafana username, port and password file set below. The Compose service images must already be local because deployment uses `--pull never`. The script validates provisioning and Prometheus rules. [Deployment script](../scripts/deploy-curveball.ps1) · [Compose configuration](../monitoring/docker-compose.live.yml) · [Phase 3 credential setup](../recovery/PHASE_3_RUNBOOK.md#optional-existing-grafana-dashboard)

```powershell
$secretDir = New-Item -ItemType Directory -Path ".cache/$project"
$acl = Get-Acl -LiteralPath $secretDir.FullName
$acl.SetAccessRuleProtection($true, $false)
$owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$rule = New-Object System.Security.AccessControl.FileSystemAccessRule($owner,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
$acl.SetAccessRule($rule)
Set-Acl -LiteralPath $secretDir.FullName -AclObject $acl
$env:C5_GRAFANA_PASSWORD_FILE = Join-Path $secretDir.FullName 'grafana-password'
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[Convert]::ToBase64String($bytes) | Set-Content -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -NoNewline -Encoding ascii
$env:C5_LIVE_VOLUME = $volume
$env:C5_LIVE_IMAGE = "teras-c5-live:phase4-$run"
$env:C5_LIVE_PROJECT = $project
$env:C5_LIVE_GRAFANA_PORT = '3300'
$env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
$compose = @('compose','-p',$project,'-f','monitoring/docker-compose.live.yml')
docker @compose pull prometheus grafana
if ($LASTEXITCODE) { throw 'Monitoring service image pull failed' }
pwsh -NoProfile -File scripts/deploy-curveball.ps1
if ($LASTEXITCODE) { throw 'Monitoring deployment failed' }
docker @compose ps
```

With screen sharing paused, copy the password using the first command below. In the browser open **http://127.0.0.1:3300**, sign in as **teras-admin**, and open **Teras Hub | Network Operations**. Clear the clipboard immediately after signing in. Pre-open **Alerting → Alert rules** in another tab. [Current dashboard configuration](../monitoring/grafana/live-dashboards/teras-c5-live.json)

```powershell
(Get-Content -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -Raw).Trim() | Set-Clipboard
# After signing in
Set-Clipboard -Value ([string]::Empty)
```

### Optional automated rehearsal · Separate shell and disposable checkout

The following are standalone acceptance runs. Rebuild creates `teras-c3:dev` and a rebuild receipt. Integration starts and tears down its own lab, exercises roles and the combined-fault sequence, and stores evidence in `.cache` by default. Curveball acceptance creates and tears down a separate C4/Grafana stack and writes a new attempt under `evidence/curveball/run-12-automated/`. Use a disposable checkout for that runner so the presentation tree stays clean. Run these only with approval for the lab and fault tests. [Rebuild](../scripts/rebuild.ps1) · [Integration](../scripts/check-integration.ps1) · [Curveball acceptance](../scripts/run-curveball-acceptance.ps1) · [Final verification](../evidence/final-2026-12-28/README.md)

```powershell
pwsh -NoProfile -File scripts/rebuild.ps1
pwsh -NoProfile -File scripts/check-integration.ps1 -Image teras-c3:dev
pwsh -NoProfile -File scripts/run-curveball-acceptance.ps1 -Image teras-c3:dev
```

## B. Show the healthy baseline

**Terminal A.** Set up the lab helper, namespace paths and an independent HTTP identity check. The PID map comes from the live lab snapshot. `$a1Net` and `$b1Net` select each tenant's source namespace for the same dual-stack TCP 8080 destinations. [Phase 4 helper](../evidence/c5-c6/phase4-run-01/demo.py) · [HTTP probe](../monitoring/live_probe.py)

```powershell
$demo = @('exec',$lab,'python3','-B',"$harness/demo.py")
docker @demo status
docker @demo operations
$state = docker exec $lab cat /monitor/status.json | ConvertFrom-Json
$a1Pid = [int]$state.namespace_pids.a1
$b1Pid = [int]$state.namespace_pids.b1
$b2Pid = [int]$state.namespace_pids.b2
if ($a1Pid -le 1 -or $b1Pid -le 1 -or $b2Pid -le 1) { throw 'Invalid lab namespace PID' }
$a1Net = "/proc/$a1Pid/ns/net"
$b1Net = "/proc/$b1Pid/ns/net"
$b2Net = "/proc/$b2Pid/ns/net"
$identityCheck = @'
import json
import sys
from monitoring.live_probe import Probe, request_identity

for family in (4, 6):
    print(json.dumps({"family": family, **vars(request_identity(Probe(family, 8080), sys.argv[1]))}))
'@
$identityCheck | docker exec -i $lab nsenter "--net=$a1Net" -- python3 -B - a2
$identityCheck | docker exec -i $lab nsenter "--net=$b1Net" -- python3 -B - b2
```

Show C4 `scope=in_sync`, `admission_enabled=false` and an empty protected ledger. In Grafana show IPv4 and IPv6 service health, A2 identity, expected start-up TCP 8081 denial, observation age and valid monitoring pipeline/history. Show **Research service · B1 → B2**, **Research service by family** and **Research observation age** with fresh Up evidence and B2 identity. C4 status is authoritative for admission. The dashboard header describes the repair contract. Save the baseline fingerprints for comparison. If these checks fail, use the archived baseline and skip live faults. [Healthy screenshot](../evidence/curveball/run-13-screenshots/01-healthy-up-dashboard.png)

## C. Reproduce the curveball

Explain the six-minute scenario using the archived 360-second reproduction. Both B1 IPv4 and IPv6 requests timed out across 73 samples. Fresh A1 → A2 service stayed healthy, the old start-up dashboard projection stayed at 1, and there was no research series. The projection comes from the old exporter mapping and dashboard query. Run 13 contains browser captures of the corrected dashboard. [Pre-fix baseline](../evidence/curveball/run-01-baseline-04/README.md) · [Corrected dashboard captures](../evidence/curveball/run-13-screenshots/README.md)

**Terminal A.** With approval, use the runner's B2-only temporary nftables table. It drops ingress TCP 8080 for both families inside the B2 namespace. Leave recovery disabled, and keep the listeners and workers running. If table creation succeeds but a later command fails, remove the table with the rollback in section E. [Accepted fault sequence](../scripts/run-curveball-acceptance.ps1)

```powershell
$table = "teras_cb_$run"
docker exec $lab nsenter "--net=$b2Net" -- nft add table inet $table
if ($LASTEXITCODE) { throw 'B2 fault table creation failed' }
docker exec $lab nsenter "--net=$b2Net" -- nft add chain inet $table input '{ type filter hook input priority -100; policy accept; }'
if ($LASTEXITCODE) { throw 'B2 fault chain creation failed' }
docker exec $lab nsenter "--net=$b2Net" -- nft add rule inet $table input tcp dport 8080 drop
if ($LASTEXITCODE) { throw 'B2 fault rule creation failed' }
$identityCheck | docker exec -i $lab nsenter "--net=$b1Net" -- python3 -B - b2
$identityCheck | docker exec -i $lab nsenter "--net=$a1Net" -- python3 -B - a2
```

Show B1 failing to reach B2 over both families while A1 still identifies A2. In Grafana show research Down and start-up healthy, then **Research service down** firing. Run 12 attempt 03 observed Down at 10.3 s and the active alert at 46.8 s after injection. These are observed service and alert timings. Webhook delivery is a separate check. Use the waiting time for section D. [Live Grafana acceptance](../evidence/curveball/run-11-live-grafana/README.md) · [Automated timings](../evidence/curveball/run-12-automated/README.md) · [Down alert screenshot](../evidence/curveball/run-13-screenshots/02-b2-fault-down-alerts.png)

## D. Show guarded refusal from the accepted combined-fault run

Keep the live lab on the B2-only fault. The validated combined scenario runs inside the integration harness, which coordinates the exact missing IPv4 rule 10, B2 fault, recovery admission, rollback and evidence collection. The interactive Phase 4 helper supports the standalone rule-10 fault. For the combined scenario, show the accepted log while the live Down alert is pending. [Combined-fault acceptance](../evidence/integration/readback-retry-run-03/README.md) · [Final harness log](../evidence/final-2026-12-28/guarded-recovery/guarded-live.jsonl)

**Terminal A.** Display the final archived refusal.

```powershell
$recorded = Get-Content evidence/final-2026-12-28/guarded-recovery/guarded-live.jsonl |
    ForEach-Object { $_ | ConvertFrom-Json }
$refusal = $recorded | Where-Object check -eq 'repair_refused_without_research_health'
[pscustomobject]@{
    Reason = $refusal.decision.reason
    MutationSubmitted = $refusal.decision.mutation_submitted
    OperationExecuted = $refusal.decision.operation_executed
    ProtectedOperations = @($refusal.protected_operations).Count
    BaselineWrites = ($recorded | Where-Object check -eq 'baseline').managed_write_attempts
    RefusalWrites = $refusal.managed_write_attempts
}
```

Expect `research_service_not_healthy`, both flags false, zero protected operations and 125 → 125 managed writes. Explain that fresh research Up evidence is required even when the exact missing rule qualifies on scope.

## E. Restore B2 manually, then demonstrate automatic rule-10 restoration

**Terminal A.** Remove only the temporary B2 table. Confirm direct B2 identity and wait for both Grafana families to return Up with fresh observations. Check C4 status before enabling admission.

```powershell
docker exec $lab nsenter "--net=$b2Net" -- nft delete table inet $table
if ($LASTEXITCODE) { throw 'B2 rollback failed' }
$identityCheck | docker exec -i $lab nsenter "--net=$b1Net" -- python3 -B - b2
docker @demo status
```

Once confirmed healthy, get approval for the rule-10 fault if needed. Enable admission for this controlled test and print the lab name.

```powershell
docker @demo enable
docker @demo status
$lab
```

**Terminal B.** Paste that lab name at the prompt. The scheduler runs with the unprivileged reader UID/GID, no added privileges, and the lab's scoped recovery credential file. Its state directory is inside the dedicated container. Wait for a healthy decision with zero eligible failures.

```powershell
$demoLabName = Read-Host 'Dedicated Phase 4 lab name'
docker exec -it $demoLabName setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all python3 -B -m recovery.guarded --enable-guarded-recovery --token-file /tmp/teras-phase3-reader/recovery --state-directory /tmp/teras-phase4-scheduler
```

**Terminal A.** Run the supported fault helper once after confirming admission is enabled and the scheduler is healthy.

```powershell
docker @demo fault
```

**Terminal B.** Follow three distinct eligible failures, the protected submission and its operation ID, and the terminal `verified` result. A local `verification_evidence_unavailable` decision can precede submission. C4 independently validates evidence at admission and rechecks it before execution. If it halts or the outcome is uncertain, inspect the original operation and use the archived result.

**Terminal A.** Display the operation and restored C4 status.

```powershell
docker @demo operations
docker @demo status
```

Show one protected record, `restore_ipv4_forward_rule_10`, `writes: 1`, `status: verified`, exact rule-10 and rule-11 readback, and the original observed fingerprint restored with the approved intent fingerprint. Expand `pre_operation_controls.checks` and `verification.post_operation_controls.checks` to show 17 passing checks each, including identity, policy denial and isolation controls. Say “We removed the B2 drop by hand. C4 made the one managed write restoring A1's IPv4 rule 10.” The original C5 Phase 4 evidence establishes the narrow repair contract. The final C7 run additionally proves research gating and the final inventory regression. The final integration log records about 25.8 s from rule fault to verified result for that run. [Original C5 acceptance](../evidence/c5-c6/phase4-run-01/acceptance.md) · [Final guarded verification](../evidence/final-2026-12-28/README.md)

## F. Show Unknown last among the fault tests

**Terminal A.** After the successful repair, terminate only the current research probe worker with approval. Check its module and generation before sending the signal. Restarting the lab is required to rerun the full sequence after worker loss.

```powershell
@'
import json
import os
import signal
from pathlib import Path

report = json.loads(Path("/monitor/research-status.json").read_text())
assert report["status"] == "running"
pid = int(report["worker_pid"])
assert pid > 1
argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
assert b"monitoring.research_probe" in argv
assert report["worker_generation"].encode() in argv
os.kill(pid, signal.SIGTERM)
'@ | docker exec -i $lab python3 -B -
if ($LASTEXITCODE) { throw 'Research worker identity check or stop failed' }
docker @demo status
docker @demo operations
```

Show both research families **Unknown**, stale/unavailable observations, and **Research observations unknown or stale** if it has fired. Use the screenshot if the alert is pending. In Terminal B show no further submission or execution, and in Terminal A show that the ledger still contains the single verified repair. A scheduler still in cooldown can display `cooldown`. Explain that ADR-007 requires fresh research Up for any protected repair. The final guarded run records worker-loss refusal and an unavailable worker; the research-only worker stop and its Grafana Unknown state are independently captured in C7. Keep the rule-10 fault helper idle here. Disable admission immediately after showing the result. [Unknown dashboard and alert](../evidence/curveball/run-13-screenshots/README.md) · [Worker-loss and ledger evidence](../evidence/final-2026-12-28/guarded-recovery/guarded-live.jsonl) · [ADR-007](adr/ADR-007.md)

```powershell
docker @demo disable
docker @demo status
```

## G. Show management authentication

This read-only check can also run during the Down alert wait, before enabling recovery. **Terminal A.** Send an unauthenticated `GET /state` from inside the lab and count the same managed-write witness used by acceptance. The response and counts are safe to display.

```powershell
@'
from http.client import HTTPConnection
from pathlib import Path

witness = Path("/tmp/teras-phase2a/managed-write-attempts")
before = len(witness.read_bytes().splitlines())
connection = HTTPConnection("127.0.0.1", 8767, timeout=5)
try:
    connection.request("GET", "/state")
    response = connection.getresponse()
    status = response.status
    response.read()
finally:
    connection.close()
after = len(witness.read_bytes().splitlines())
print(f"HTTP {status}; managed writes {before} -> {after}; delta {after - before}")
assert status == 401 and before == after
'@ | docker exec -i $lab python3 -B -
```

Expect HTTP **401** and **zero additional writes**. C4 binds within the lab's loopback namespace and publishes no host management port. Grafana is separately published on host loopback. C4 authorizes operator and recovery credentials for distinct routes. The archived role suite also checks HTTP 403 when recovery credentials are used for an operator plan. [Role receipts](../evidence/final-2026-12-28/guarded-recovery/roles.jsonl) · [Role acceptance checks](../tests/phase2a_live_acceptance.py) · [ADR-006](adr/ADR-006.md)

## H. Shut down the dedicated lab

**Terminal A.** Disable admission and verify it is false if C4 is reachable. **Terminal B.** Stop the scheduler with Ctrl+C. **Terminal A.** Bring down only this Compose project, remove only its lab and volume, then remove the run-specific image tags and password file. If a container or service becomes uncertain during the demonstration, stop the fault sequence and proceed to scoped cleanup. [Phase 4 cleanup](../recovery/PHASE_4_RUNBOOK.md)

```powershell
docker @demo disable
docker @demo status
```

After stopping Terminal B's scheduler:

```powershell
pwsh -NoProfile -File scripts/deploy-curveball.ps1 -Stop
docker stop --timeout 32 $lab
docker rm $lab
docker volume rm $volume
docker image rm $env:C5_LIVE_IMAGE $c3 $c2
Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE
Remove-Item -LiteralPath $secretDir.FullName
Remove-Item Env:C5_LIVE_PROJECT,Env:C5_LIVE_VOLUME,Env:C5_LIVE_IMAGE,Env:C5_LIVE_GRAFANA_PORT,Env:C5_GRAFANA_ADMIN_USER,Env:C5_GRAFANA_PASSWORD_FILE
```

## Presenter cheat sheet

| Approx. | Run | Show and say | Expected / backup |
|---|---|---|---|
| 25 s | B · status and identity checks | Both tenants use the same addresses in different overlays. Show identities, freshness, expected 8081 denial and disabled admission. | C4 in sync; A2 and B2 over both families. [Healthy capture](../evidence/curveball/run-13-screenshots/01-healthy-up-dashboard.png) |
| 55–70 s | C · B2 fault; D · archived refusal while alert settles | Old start-up coverage stayed green for the six-minute research outage. Show B1 failure, live research Down and the alert. The accepted combined fault produced zero writes. | Start-up stays healthy; refusal 125 → 125. [Baseline](../evidence/curveball/run-01-baseline-04/README.md) · [Down captures](../evidence/curveball/run-13-screenshots/README.md) · [Combined acceptance](../evidence/integration/readback-retry-run-03/README.md) |
| 55–75 s | E · rollback B2, enable, start scheduler, fault rule 10 once | B2 comes back by manual rollback. C4 repairs the approved missing rule automatically and verifies it. | One write, exact readback and 17 + 17 checks. [Final guarded log](../evidence/final-2026-12-28/guarded-recovery/guarded-live.jsonl) |
| 20–50 s | F · stop research worker, show state, disable | Research observations are now unavailable. Recovery requires fresh research Up. | Unknown, no additional operation. [Unknown captures and alert](../evidence/curveball/run-13-screenshots/README.md) |
| 15–25 s | G · unauthenticated read | The lab's management API is loopback-only and requires authentication. | HTTP 401 and zero write delta. [Final role verification](../evidence/final-2026-12-28/README.md#guarded-recovery-check-guarded-recovery) |
| 10 s on stage | H · confirm disabled and stop scheduler | Recovery admission is off. Finish resource cleanup after the presentation if needed. | Disabled. [Clean shutdown receipt](../evidence/final-2026-12-28/guarded-recovery/stop.txt) |

Rehearse once with the approved Docker lab and actual presenter terminals. Check the B1/A1 output, alert tabs, scheduler decision and operation log, then verify the cleanup removes the named resources and secret. Time the sequence with the group's speaker handoffs and keep the archive tabs ready in case provisioning, alerts or recovery exceed the slot.
