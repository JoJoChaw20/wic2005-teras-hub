# Phase 2A live acceptance commands

All host commands ran from the repository root in Windows PowerShell. The live C4 lab and read-only monitoring container were dedicated to this run. No fixture passed a generated bearer credential via process arguments or Docker environment options.

| Step | Command or exact command file |
|---|---|
| Git and upstream | `git status --short --branch`, `git rev-parse HEAD`, `git diff --cached --exit-code`, `git diff --check`, `git ls-remote origin refs/heads/main refs/heads/feature/c5-c6-integration`. The tracked and untracked reviewed Phase 2A diffs were captured with `git diff HEAD --` and `git diff --no-index -- /dev/null <path>`. |
| Docker and environment | `docker version`, `docker compose version`, `docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'`, `docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}'`, `docker network ls --format '{{.Name}}'`, `docker volume ls --format '{{.Name}}'`. |
| Image builds | `docker build -f topology/Dockerfile -t teras-c2:phase2a-71c6d4 topology`; `docker build -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase2a-71c6d4 -t teras-c3:phase2a-71c6d4 comparison`. |
| Lab start | `& "$e/start.ps1"`. [Bootstrap](start-lab.py) calls the reviewed `tests/phase2a_live_acceptance.py` start routine and adds a dedicated shared volume path and an isolated draft intent copy. It retains only plan and operation history across the operator-only restart. |
| Live checks | `& "$e/checks.ps1"`. This runs the reviewed harness and the extended [live checks](live-check.py) through the actual C4 listener. |
| Credential fixtures | `docker run --rm --pull never --network none --cap-drop ALL -e PYTHONPATH=/lab -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B "/lab/$e/credential-check.py"`. The production CLI runs with a runtime-constructor tripwire. |
| Exporter | `docker run -d --name $exporter --label "org.teras-hub.acceptance=$exporter" --network none --cap-drop ALL --read-only --security-opt no-new-privileges --pull never -v "${volume}:/monitor:ro" teras-c5-live:phase1c-check`. Then `Get-Content -Raw "$e/exporter-check.py" \| docker exec -i $exporter python -B -`. Inspect format is preserved in the recorded runtime evidence. |
| Targeted regressions | `docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B -m unittest discover -s <folder> -p <pattern> -v`. Arguments were `tests / test_c4_*.py`, `security/tests / test*.py`, `monitoring/tests / test_live_monitor.py` and `monitoring/tests / test_live_history.py`. |
| Operator-only restart | `& "$e/stop-and-restart.ps1"`. It observes worker/listener cleanup and snapshot removal, then reruns the live checks against the new generation. |
| Tenant namespace check | `docker exec $lab python3 -B "/lab/$e/live-check.py" isolate`. Only TCP loopback port 8767 was checked from the four owned endpoint namespaces. |
| Cleanup | `& "$e/cleanup.ps1"`. Scoped label checks protect unrelated Docker resources. `python -B "$e/verify-results.py"` checks normalized JSON records, state comparison, and shutdown witnesses. `python -B evidence/c5/phase1c-live-run-01/verify-docker-inventory.py` checks the unchanged underlying Docker inventory. |

Initialize `$e`, `$lab`, `$exporter`, image tags and volume with `. evidence/c6/phase2a-live-run-01/variables.ps1`. Run-specific logs contain PowerShell's native stderr formatting for normal Docker progress or test stderr. The actual native exit status is checked in the scripts.

The original concurrency transcript occasionally puts two complete JSON objects on one line. It is preserved. The comparison script parses each object separately and writes a normalized status file. The evidence runner now serializes output. The application source was unchanged.
