# Phase 2A protected C4 API

C4 remains the sole managed network writer. The C4 loopback service uses C6's existing URL-safe bearer token format, duplicate-header checks and constant-time SHA-256 digest comparison. A C4 token maps to one role. The network operator can use the existing intent catalog and plan/apply pipeline. An enrolled C5 credential can read a minimal state summary. Grafana stays notification-only and the recovery adapter remains simulated.

Before Phase 2A, C4 used a single token, let the caller select the apply origin and exposed plan and operation records to any authenticated caller. C6 already protected its independent `POST /management` validation endpoint with one token, a device and operation allowlist, a read-only approved intent snapshot, path and symlink checks, and redacted audit events. That endpoint and its CLI contract are unchanged.

## Credentials and migration

Generate independent values with `secrets.token_urlsafe(32)`. For a dedicated Linux lab, store each in a private directory owned by the service account, with the directory at mode `0700` and files at `0600` or `0400`. Supply the files using `serve --operator-token-file /private/operator --recovery-token-file /private/recovery`. These arguments are paths. The loader requires an owner-only regular file and rejects links, ambiguous operator configuration, invalid token formats and identical C4 role credentials. Use one token per file, optionally ending in a single LF. Rotate credentials by replacing the files and restarting the service. Keep tokens out of Git, command arguments, Docker environment options, logs and evidence.

An existing operator setup can continue to provide `TERAS_HUB_MANAGEMENT_TOKEN` to C4 through its private bootstrap. C4 consumes and removes it before starting the lab and its subprocesses. That variable enrolls the operator only. Omitting the recovery file leaves recovery access disabled. Existing C6 validation clients continue to use their own `TERAS_HUB_MANAGEMENT_TOKEN` on the C6 service. Provision independent C4 and C6 service credentials when deploying both.

The storage and network boundary assumes a trusted lab administrator and Linux container. Both C4 listener addresses remain loopback only. Remote administration follows the existing secure tunnel design in ADR-006. Phase 2A does not add a tenant or management bridge path.

## Endpoint permissions

| Endpoint | Network operator | C5 recovery service |
|---|---|---|
| `GET /state` | Full existing managed readback | Only `intent_fingerprint`, `observed_fingerprint` and `in_sync` |
| `POST /plan` | Existing catalogued intent names | Denied |
| `POST /apply` | The operator's current single-use plan | Denied |
| `GET /plans/{id}` | Operator-owned plans and earlier history | Denied |
| `GET /operations/{id}` | Operator-owned operations and earlier history | Denied |

Recovery denial happens before body processing or plan lookup. Missing or invalid authentication returns 401. An authenticated role denied by the matrix returns 403. Valid routes with unsupported methods return 405 for principals allowed on the route. Unknown routes and inaccessible individual records return 404. There are no general filesystem or command endpoints.

Plans and operations carry a server-assigned role. The API derives the apply origin from authentication. An omitted origin and the old explicit `"origin": "operator"` both work for an operator. A mismatched origin is refused and an extra role field fails request validation. Previously stored records without a role remain operator-readable. Persisted plans from an earlier service run still expire. Phase 2A does not assign a per-person identity to clients sharing the operator credential. The trusted in-process test and startup workflows still use the existing C4 engine.

C4 checks role and record ownership before apply under the existing writer lock. Intent and observed fingerprint checks, stale/used/expired handling, write ordering, verification and rollback remain in effect. Request parsing rejects ambiguous authorization and body framing, duplicate JSON fields and out-of-bounds bodies. Errors use fixed response codes. Audit entries include a role when authenticated, a fixed route or event name, and server-generated record IDs for successful operations. The admission audit must succeed before entering the engine. An audit failure after a completed apply can still leave a stored operation. Durable reconciliation remains Phase 2C work. Phase 2B still owns the future narrow restoration and mutation admission contract. There is no live C5 writer in Phase 2A.

## Offline verification

Run from the repository root in PowerShell with the existing local verification and Phase 1C images. The C4 driver is a test double for these tests. The full privileged `tests/run_c4_tests.sh` lab workflow is separate.

```powershell
$regression = @'
import subprocess
from pathlib import Path

def run(*command):
    print("+", " ".join(command) if command[0] != "sh" else "sh tests/run_c1_tests.sh (normalized line endings)", flush=True)
    subprocess.run(command, check=True)

run("pyang", "--strict", "yang/teras-hub.yang")
run("sh", "-c", Path("tests/run_c1_tests.sh").read_text(), "tests/run_c1_tests.sh")
for folder, pattern in (
    ("tests", "test_c2_model.py"),
    ("tests", "test_c3_*.py"),
    ("tests", "test_c4_*.py"),
    ("monitoring/tests", "test_live_monitor.py"),
    ("monitoring/tests", "test_live_history.py"),
    ("monitoring/tests", "test_live_config.py"),
    ("recovery/tests", "test*.py"),
    ("security/tests", "test*.py"),
):
    run("python3", "-B", "-m", "unittest", "discover", "-s", folder, "-p", pattern, "-v")
'@
$regression | docker run -i --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B -
docker run --rm --pull never --network none --cap-drop ALL --user 0:0 --group-add 65534 -e PYTHONPATH=/lab:/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-live:phase1c-check -B -m unittest discover -s monitoring/tests -p 'test*exporter.py' -v
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 check config /etc/prometheus/live.yml
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 test rules live-rules.test.yml
```

## Prepared privileged acceptance

Run only after separate live authorization. The test uses the built-in baseline, no policy faults, and no published ports. The driver witness counts attempted managed writes before the corresponding device command. It also proves the witness saw baseline build writes. The checker compares the count, operation IDs, operator plan bytes and fingerprints over the rejection batch, then exercises an authenticated no-op operator apply. Both credentials are generated and consumed inside the lab. The repository mount is read-only. Copy only the redacted audit file if evidence is needed.

```powershell
$id = [guid]::NewGuid().ToString('N').Substring(0,10)
$lab = "teras-phase2a-$id"
$c2 = "teras-c2:phase2a-$id"
$c3 = "teras-c3:phase2a-$id"
New-Item -ItemType Directory -Path .cache -Force | Out-Null
docker build -f topology/Dockerfile -t $c2 topology
if ($LASTEXITCODE) { throw 'C2 build failed' }
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $c3 comparison
if ($LASTEXITCODE) { throw 'C3 build failed' }

docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 $c3 -B /lab/tests/phase2a_live_acceptance.py start
if ($LASTEXITCODE) { throw 'Lab launch failed' }

try {
    $deadline = (Get-Date).AddSeconds(110)
    do {
        $logs = docker logs $lab 2>&1
        if ($logs -match '^C4 listening') { break }
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { throw 'Lab exited' }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    if (-not ($logs -match '^C4 listening')) { throw 'C4 startup timed out' }
    docker inspect --format 'Network={{.HostConfig.NetworkMode}} PidMode={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{range .Mounts}}{{.Destination}}(RW={{.RW}}) {{end}}' $lab
    docker exec $lab ss -lntH 'sport = :8767'
    docker exec $lab python3 -B /lab/tests/phase2a_live_acceptance.py check
    if ($LASTEXITCODE) { throw 'Acceptance check failed' }
    docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" ".cache/$lab-audit.jsonl"
    if ($LASTEXITCODE) { throw 'Audit capture failed' }
} finally {
    $labels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
    if ($labels.'org.teras-hub.acceptance' -ne $lab) { throw 'Owned lab label missing' }
    docker stop --timeout 30 $lab
    docker rm $lab
    docker image rm $c3 $c2
}
```

Expect `Network=none`, a private PID namespace, a read-only `/lab` mount, no port bindings or Docker socket, and the listener at `127.0.0.1:8767`. The checker must report equal baseline and final write counts, equal state fingerprints, and exactly one extra successful no-op operator operation. The credentials remain in the removed lab container.
