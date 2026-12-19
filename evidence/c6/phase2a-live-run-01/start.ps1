. 'evidence/c6/phase2a-live-run-01/variables.ps1'
docker volume create $volume
if($LASTEXITCODE){throw 'Volume creation failed'}
docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 $c3 -B "/lab/$e/start-lab.py"
if($LASTEXITCODE){throw 'Lab launch failed'}
