& {
    $ErrorActionPreference = 'Continue'
    docker build --progress plain -f topology/Dockerfile -t teras-c2:phase1a-live-run-02 .
    if ($LASTEXITCODE -ne 0) { return }
    docker build --progress plain -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase1a-live-run-02 -t teras-c3:phase1a-live-run-02 .
} *>&1 | Tee-Object -FilePath evidence/c5/phase1a-live-run-02/build.txt
exit $LASTEXITCODE

