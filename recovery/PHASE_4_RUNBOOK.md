# Manual guarded-recovery demonstration

Run from the repository root in PowerShell. The demonstrated fault is one deletion of the approved A1-to-A2 IPv4 TCP 8080 forward flow inside the dedicated lab. Keep the same PowerShell window for cleanup. The lab always starts with automatic recovery disabled.

```powershell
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
docker logs --follow $lab
```

When C4 reports its loopback listener, leave the log view with Ctrl+C. For the optional Grafana stack, use the [Grafana section of the Phase 3 runbook](PHASE_3_RUNBOOK.md#optional-existing-grafana-dashboard) with the current `$project` and `$volume`. Browse to **http://127.0.0.1:3300**, sign in as **teras-admin** with the generated password file and open **Teras Hub | Network Operations**.

The dashboard header describes the evidence-gated repair contract; it does not
assert the live admission state. Use `docker @demo status` to check actual C4
admission and `docker @demo operations` to inspect recorded outcomes. The live
dashboard now separates startup A1 → A2 and research B1 → B2 HTTP identity,
family status and observation freshness. Research Down, Unknown or stale
evidence blocks the protected rule-10 repair; see [ADR-007](../docs/adr/ADR-007.md).

In this terminal prepare the operator commands and the isolated scheduler command.

```powershell
$demo = @('exec',$lab,'python3','-B',"$harness/demo.py")
docker @demo status
$lab
docker @demo enable
```

In a second terminal, enter the printed lab name and run the scheduler.

```powershell
$demoLabName = Read-Host 'Dedicated Phase 4 lab name'
docker exec -it $demoLabName setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all python3 -B -m recovery.guarded --enable-guarded-recovery --token-file /tmp/teras-phase3-reader/recovery --state-directory /tmp/teras-phase4-scheduler
```

Wait for the healthy decision with zero failures. In the first terminal run the exact fault helper once.

```powershell
docker @demo fault
```

Watch the scheduler for eligible failures, a protected submission with an operation ID, and a terminal `verified` operation. The protected record includes the count of actual write attempts, the configuration result and the pre- and post-operation controls. If the scheduler halts or verification is uncertain, leave the fault helper alone and inspect the original operation first.

```powershell
docker @demo operations
docker @demo status
docker @demo disable
```

For the presentation, capture the healthy dashboard with IPv4 and IPv6 service, the scheduler decision with the operation ID, and the verified result showing A2 and B2 identity, both 8081 denial checks and the positive controls. Grafana scrapes every five seconds. A temporary service gap may appear on the dashboard. The operation timestamps provide the precise measurement.

Stop the scheduler with Ctrl+C in its terminal, then remove the named resources you created.

```powershell
if ($compose) { docker @compose down --volumes }
docker stop --timeout 32 $lab
docker rm $lab
docker volume rm $volume
if ($compose) { docker image rm $env:C5_LIVE_IMAGE }
docker image rm $c3 $c2
if ($secretDir) {
    Remove-Item -LiteralPath (Join-Path $secretDir.FullName 'grafana-password')
    Remove-Item -LiteralPath $secretDir.FullName
}
```
