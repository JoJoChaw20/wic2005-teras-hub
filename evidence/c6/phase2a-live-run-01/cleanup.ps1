$ErrorActionPreference='Stop'
. 'evidence/c6/phase2a-live-run-01/variables.ps1'
foreach($container in @($lab,$exporter)){
    $labels=docker inspect --format '{{json .Config.Labels}}' $container | ConvertFrom-Json
    if($labels.'org.teras-hub.acceptance' -ne $container){throw "Ownership check failed: $container"}
}
& "$e/stop-and-restart.ps1" -Final
docker rm $lab
if($LASTEXITCODE){throw 'C4 lab removal failed'}
docker stop --timeout 15 $exporter
if($LASTEXITCODE){throw 'Exporter stop failed'}
docker rm $exporter
if($LASTEXITCODE){throw 'Exporter removal failed'}
docker volume rm $volume
if($LASTEXITCODE){throw 'Observation volume removal failed'}
docker image rm $c3 $c2
if($LASTEXITCODE){throw 'Acceptance image tags not removed'}
