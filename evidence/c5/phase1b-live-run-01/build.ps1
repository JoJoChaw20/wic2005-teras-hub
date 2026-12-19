& {
    $ErrorActionPreference = 'Continue'
    docker build --progress plain -f topology/Dockerfile -t teras-c2:phase1b-live-run-01 topology
    if ($LASTEXITCODE -ne 0) { return }
    docker build --progress plain -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase1b-live-run-01 -t teras-c3:phase1b-live-run-01 comparison
} *>&1 | Tee-Object -FilePath evidence/c5/phase1b-live-run-01/build.txt
exit $LASTEXITCODE


