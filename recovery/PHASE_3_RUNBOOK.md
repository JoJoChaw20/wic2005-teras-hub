# Manual Phase 3 observation-only demonstration

Run from the repository root in Windows PowerShell with Docker Desktop in Linux-container mode. The lab uses private PID and network namespaces, a read-only repository mount and a dedicated labeled snapshot volume. The bootstrap generates private credentials inside the lab and makes only the C5 credential available to the unprivileged observer. Keep this PowerShell window for cleanup.

## Start the lab

```powershell
$run = [guid]::NewGuid().ToString('N').Substring(0, 10)
$project = "teras-phase3-$run"
$lab = "$project-lab"
$volume = "$project-monitor"
$c2 = "teras-c2:phase3-$run"
$c3 = "teras-c3:phase3-$run"
$bootstrap = '/lab/evidence/c5-c6/phase3-run-01/bootstrap.py'
docker build -f topology/Dockerfile -t $c2 topology
if ($LASTEXITCODE) { throw 'C2 build failed' }
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $c3 comparison
if ($LASTEXITCODE) { throw 'C3 build failed' }
docker volume create --label "org.teras-hub.acceptance=$volume" $volume
if ($LASTEXITCODE) { throw 'Monitor volume creation failed' }
docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 $c3 -B $bootstrap
if ($LASTEXITCODE) { throw 'Lab launch failed' }
docker logs --follow $lab
```

Once the log shows the C4 loopback listener, press Ctrl+C to exit the log view. This leaves the lab running. Define the observer command once and run it for a bounded demo.

```powershell
$observer = @('exec','-it',$lab,'setpriv','--reuid=65534','--regid=65534','--clear-groups','--no-new-privs','--bounding-set=-all','python3','-B','-m','recovery.live_observer','--observation-only','--token-file','/tmp/teras-phase3-reader/recovery')
docker @observer --polls 9
```

Expect an initial `awaiting_readback_bracket` and then `healthy` with `eligible_failures=0`, `scope=in_sync`, `mutation_submitted=false` and `operation_executed=false`. The healthy decision covers dual-stack ICMP, verified A2 TCP 8080, and expected TCP 8081 denial. Use the same command without `--polls 9` to watch decision transitions. Ctrl+C stops the observer.

## Optional existing Grafana dashboard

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
$env:C5_LIVE_IMAGE = "teras-c5-live:phase3-$run"
$env:C5_LIVE_GRAFANA_PORT = '3300'
$env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
$compose = @('compose','-p',$project,'-f','monitoring/docker-compose.live.yml')
docker @compose config --quiet
if ($LASTEXITCODE) { throw 'Compose validation failed' }
docker build -f monitoring/exporter/Dockerfile.live -t $env:C5_LIVE_IMAGE .
if ($LASTEXITCODE) { throw 'Monitoring image build failed' }
docker @compose up -d --no-build
if ($LASTEXITCODE) { throw 'Monitoring stack startup failed' }
```

The exporter and notification receiver share the image built above. Use the same PowerShell session and project variables for startup and cleanup. Open **http://127.0.0.1:3300** and sign in as **teras-admin** using the password in `$env:C5_GRAFANA_PASSWORD_FILE`. Open **Teras Hub | Network Operations** from Dashboards. The accepted dashboard shows dual-stack reachability, A2 identity, expected denial and valid fresh history while the collector runs. The observation-only decisions appear in the CLI. [Phase 1C deployment](../monitoring/LIVE_PHASE_1C.md)

## Demonstrate infrastructure failure and restore

Terminate only the validated Phase 1 worker in the dedicated lab. This closes its owned monitoring listeners without changing tenant policy. The worker identity check prevents signaling a reused or unexpected PID.

```powershell
@'
import json, os, signal
from pathlib import Path
report = json.loads(Path("/monitor/status.json").read_text())
assert report["status"] == "running"
pid = report["worker_pid"]
argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
assert b"monitoring.live_probe" in argv
assert report["worker_generation"].encode() in argv
os.kill(pid, signal.SIGTERM)
'@ | docker exec -i $lab python3 -B -
Start-Sleep -Seconds 3
docker @observer --polls 2
```

Expect `monitoring_unavailable`, zero eligible failures, and both mutation flags false. If Grafana is open, it will show unavailable monitoring after the next scrapes. Restart the dedicated lab to restore the collector and establish a new generation. This runs a normal C4 startup build.

```powershell
docker restart --timeout 30 $lab
docker logs --follow $lab
```

After the C4 listener appears, exit the log view with Ctrl+C. Run `docker @observer --polls 9` again and look for `healthy` with a new lab generation. Verify the protected operation journal is empty using a read-only SQLite query.

```powershell
@'
import sqlite3
from pathlib import Path
path = Path("/tmp/teras-phase2a/store/protected-recovery/operations.sqlite")
with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as journal:
    count = journal.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
    print(f"Protected recovery operations: {count}")
    assert count == 0
'@ | docker exec -i $lab python3 -B -
```

## Scoped cleanup

```powershell
if ($compose) { docker @compose down --volumes }
docker stop --timeout 30 $lab
docker rm $lab
docker volume rm $volume
if ($compose) { docker image rm $env:C5_LIVE_IMAGE }
docker image rm $c3 $c2
if ($secretDir) {
    Remove-Item -LiteralPath (Join-Path $secretDir.FullName 'grafana-password')
    Remove-Item -LiteralPath $secretDir.FullName
}
```
