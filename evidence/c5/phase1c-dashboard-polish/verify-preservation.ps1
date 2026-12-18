$ErrorActionPreference = 'Stop'
$e = 'evidence/c5/phase1c-dashboard-polish'
$repo = (Get-Location).Path
$prior = Get-ChildItem -LiteralPath evidence -File -Recurse |
    Where-Object { $_.FullName -notlike "$repo\evidence\c5\phase1c-dashboard-polish\*" } |
    ForEach-Object { '{0} {1}' -f (Get-FileHash -LiteralPath $_.FullName).Hash,$_.FullName.Substring($repo.Length+1) } |
    Sort-Object
$prior | Set-Content -Encoding UTF8 "$e/evidence-after.sha256"
if (Compare-Object $prior (Get-Content "$e/evidence-before.sha256")) { throw 'Previously captured evidence changed' }
$paths = @(git -c core.safecrlf=false diff --name-only HEAD --) + @(git ls-files --others --exclude-standard | Where-Object { $_ -notlike 'evidence/*' })
$paths | Sort-Object -Unique | ForEach-Object { '{0} {1}' -f (Get-FileHash -LiteralPath $_).Hash,$_ } | Set-Content -Encoding UTF8 "$e/implementation-after.sha256"
$difference = @(Compare-Object (Get-Content "$e/implementation-before.sha256") (Get-Content "$e/implementation-after.sha256"))
if ($difference.Count -ne 2 -or @($difference | Where-Object {$_.InputObject -notlike '* monitoring/grafana/live-dashboards/teras-c5-live.json'}).Count) { throw 'Unexpected source changes' }
git -c core.safecrlf=false diff --check
if ($LASTEXITCODE) { throw 'Git whitespace check failed' }
$head = git rev-parse HEAD
if ($head -ne 'a7af86184a35cab2f4a777df1eb688dc420908de') { throw 'Git baseline changed' }
"$($prior.Count) prior evidence hashes matched. Only the provisioned dashboard JSON changed. HEAD $head. git diff --check passed."
