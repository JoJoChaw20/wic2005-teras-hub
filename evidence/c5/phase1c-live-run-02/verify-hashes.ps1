$ErrorActionPreference = 'Stop'
$e = 'evidence/c5/phase1c-live-run-02'
$root = (Get-Location).Path
if ((git branch --show-current) -ne 'feature/c5-c6-integration') { throw 'Branch differs' }
if ((git rev-parse HEAD) -ne 'a7af86184a35cab2f4a777df1eb688dc420908de') { throw 'HEAD differs' }
function HashInventory([string[]]$Directories) {
    Get-ChildItem -LiteralPath $Directories -File -Recurse | ForEach-Object {
        '{0} {1}' -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash,$_.FullName.Substring($root.Length+1)
    } | Sort-Object
}
$older = HashInventory @('evidence/c5/phase1a-live-run-01','evidence/c5/phase1a-live-run-02','evidence/c5/phase1b-live-run-01')
$run01 = HashInventory @('evidence/c5/phase1c-live-run-01')
$older | Set-Content -Encoding UTF8 "$e/history-after.txt"
$run01 | Set-Content -Encoding UTF8 "$e/run-01-after.txt"
if ($older.Count -ne 90 -or (Compare-Object $older (Get-Content "$e/history-before.txt"))) { throw 'Phase 1A/1B evidence changed' }
if ($run01.Count -ne 162 -or (Compare-Object $run01 (Get-Content "$e/run-01-before.txt"))) { throw 'Phase 1C run-01 evidence changed' }
$files = @(git -c core.safecrlf=false diff --name-only HEAD --) + @(git ls-files --others --exclude-standard | Where-Object { $_ -notlike 'evidence/*' })
$files | Sort-Object -Unique | ForEach-Object { '{0} {1}' -f (Get-FileHash -LiteralPath $_).Hash,$_ } | Set-Content -Encoding UTF8 "$e/implementation-after.txt"
$changed = @(Compare-Object (Get-Content "$e/implementation-before.txt") (Get-Content "$e/implementation-after.txt"))
$dashboard = 'monitoring/grafana/live-dashboards/teras-c5-live.json'
if ($changed.Count -ne 2 -or @($changed | Where-Object { $_.InputObject -notlike "* $dashboard" }).Count) { throw 'Unexpected implementation change' }
'Verified identical SHA-256 inventories for 90 Phase 1A/1B files and 162 previous Phase 1C files.'
"Only implementation change: $dashboard"
