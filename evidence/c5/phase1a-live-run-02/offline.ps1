$out = 'evidence/c5/phase1a-live-run-02'
$suite = @'
import subprocess
from pathlib import Path

def run(*args):
    print('+', ' '.join(args[:2]), flush=True) if args[0] == 'sh' else print('+', ' '.join(args), flush=True)
    subprocess.run(args, check=True)

run('pyang', '--strict', 'yang/teras-hub.yang')
run('sh', '-c', Path('tests/run_c1_tests.sh').read_text(), 'tests/run_c1_tests.sh')
for path, pattern in (
    ('tests', 'test_c2_model.py'),
    ('tests', 'test_c3_*.py'),
    ('tests', 'test_c4_*.py'),
    ('monitoring/tests', 'test_live_monitor.py'),
    ('recovery/tests', 'test*.py'),
    ('security/tests', 'test*.py'),
):
    run('python3', '-B', '-m', 'unittest', 'discover', '-s', path, '-p', pattern, '-v')
'@
$suite | docker run -i --rm --pull=never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B - *>&1 | Tee-Object -FilePath "$out/offline-core.txt"
$coreExit = $LASTEXITCODE
docker run --rm --pull=never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-fixes-exporter:latest -B -m unittest discover -s monitoring/tests -p test_exporter.py -v *>&1 | Tee-Object -FilePath "$out/offline-exporter.txt"
if ($coreExit -ne 0) { exit $coreExit }
exit $LASTEXITCODE
