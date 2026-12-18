function Wait-LiveSnapshot {
    $deadline = (Get-Date).AddSeconds(110)
    do {
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { throw 'C4 lab exited' }
        $raw = docker exec $lab cat /monitor/status.json 2>$null | ConvertFrom-Json
        if ($raw.status -eq 'failed') { throw "Collector failed: $($raw.reason)" }
        if ($raw.status -eq 'running' -and $raw.history.valid) { return $raw }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw 'No running snapshot'
}
$stateCheck = @'
import json
from pathlib import Path
from urllib.request import Request, urlopen
token = Path('/tmp/phase1a-token').read_text(encoding='ascii')
request = Request('http://127.0.0.1:8767/state', headers={'Authorization': 'Bearer ' + token})
with urlopen(request, timeout=30) as response:
    state = json.load(response)
print(json.dumps(dict(
    intent=state['intent_fingerprint'], observed=state['observed_fingerprint'], in_sync=state['in_sync'],
    operations=sorted(p.name for p in Path('/tmp/teras-c4/store/operations').glob('*.json')),
)))
'@
function Read-C4State {
    $stateCheck | docker exec -i $lab python3 -B - | ConvertFrom-Json
}
$first = Wait-LiveSnapshot
$before = Read-C4State
if (-not $before.in_sync) { throw 'C4 baseline is out of sync' }
docker @compose up -d --no-build --pull never
if ($LASTEXITCODE) { throw 'Monitoring stack startup failed' }
docker @compose exec -T exporter ls -ln /monitor/session.json /monitor/status.json
