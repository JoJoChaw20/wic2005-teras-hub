$out = 'evidence/c5/phase1b-live-run-01'
$checks = @'
set -e
python3 -B -m unittest discover -s monitoring/tests -p 'test_live_*.py' -v
python3 -B -m unittest discover -s recovery/tests -p 'test*.py' -v
'@
$checks = $checks -replace "`r`n", "`n"
docker run --rm --pull=never --network none --cap-drop ALL `
    -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint /bin/sh `
    teras-c6-verification:latest -c $checks *>&1 | Tee-Object -FilePath "$out/offline-targeted.txt"
exit $LASTEXITCODE
