$e = 'evidence/c5/phase1c-live-run-01'
$repo = (Get-Location).Path
git status --short --branch
$commit = git rev-parse HEAD
if ($commit -ne 'a7af86184a35cab2f4a777df1eb688dc420908de') { throw 'Unexpected HEAD' }
git diff --check
if ($LASTEXITCODE) { throw 'Whitespace errors in the implementation diff' }
git diff --exit-code HEAD -- evidence/c5/phase1a-live-run-01 evidence/c5/phase1a-live-run-02 evidence/c5/phase1b-live-run-01
if ($LASTEXITCODE) { throw 'Historical evidence diff detected' }
$hashes = Get-ChildItem -LiteralPath evidence/c5/phase1a-live-run-01,evidence/c5/phase1a-live-run-02,evidence/c5/phase1b-live-run-01 -Recurse -File |
    ForEach-Object { '{0} {1}' -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash,$_.FullName.Substring($repo.Length+1) }
$hashes | Sort-Object | Set-Content -Encoding UTF8 "$e/historical-sha256-final.txt"
if ($hashes.Count -ne 90 -or (Compare-Object (Get-Content "$e/historical-sha256-before.txt") $hashes)) { throw 'Historical evidence changed' }
$tracked = (git diff HEAD -- | Out-String).Trim()
if ($tracked -cne (Get-Content "$e/tracked-phase1c.diff" -Raw).Trim()) { throw 'Tracked implementation changed' }
$untracked = (git ls-files --others --exclude-standard | Where-Object { $_ -notlike 'evidence/*' } |
    ForEach-Object { git diff --no-index -- /dev/null $_ 2>$null } | Out-String).Trim()
if ($untracked -cne (Get-Content "$e/untracked-phase1c.diff" -Raw).Trim()) { throw 'Untracked implementation changed' }
'90 historical hashes matched. Tracked and untracked implementation diff unchanged. HEAD verified.'
