$guide = Get-Content -Raw -Encoding UTF8 monitoring/LIVE_PHASE_1A.md
$match = [regex]::Match($guide, '(?ms)^\$boot = @''\r?\n(.*?)\r?\n''@\r?$')
if (-not $match.Success -or -not $match.Groups[1].Value.Contains("'--monitor']")) {
    throw 'Expected Phase 1A bootstrap missing'
}
$boot = $match.Groups[1].Value.Replace("'--monitor']", "'--monitor', '--monitor-share', '/monitor']")
$runArgs = @('run','-d','--init','--name',$lab,'--label',"org.teras-hub.acceptance=$lab",
             '--privileged','--network','none','--pull=never',
             '-e','PYTHONDONTWRITEBYTECODE=1','-v',"${PWD}:/lab:ro",
             '-v',"${env:C5_LIVE_VOLUME}:/monitor",'-w','/lab','--entrypoint','python3',
             $c3,'-B','-c',$boot)
docker @runArgs
if ($LASTEXITCODE) { throw 'C4 lab startup failed' }
docker logs $lab 2>&1
