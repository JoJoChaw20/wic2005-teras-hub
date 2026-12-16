"""Run C3 in the disposable Linux lab: python -m comparison.run --help."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

import yaml

from automation.validate import fingerprint, validate
from comparison.backends import Stage
from comparison.environment import require_nft_bridge
from comparison.policy import check_supported
from comparison.experiment import endpoint_macs
from comparison.probes import connectivity, http, measurements, packet_matrix, ready, services
from topology.c2_lab import Lab
from topology.model import compile_plan
from topology.routing import expected_fabric, read_fabric

ROOT = Path(__file__).resolve().parents[1]


def checked_intent(path, output):
    # Validate and consume a single private snapshot; don't reread mutable input.
    snapshot = output / 'intent.yaml'
    snapshot.write_bytes(path.read_bytes())
    ok, message, digest = validate(snapshot)
    if not ok:
        raise ValueError(message)
    intent = yaml.safe_load(snapshot.read_text())
    if fingerprint(intent) != digest:
        raise ValueError('Intent snapshot changed')
    check_supported(intent)
    return intent, digest


def fault_tests(lab, stage, output):
    results = []
    faults = [('link-1', [1]), ('s1', [1, 3, 5]), ('s2', [2, 4, 6])]
    for label, ids in faults:
        links = [x for x in lab.plan['links'] if x['id'] in ids]
        try:
            start = time.monotonic()
            for link in links:
                lab.cmd(link['spine'], 'ip', 'link', 'set', link['spine_port'], 'down')
            lab.wait_routes(down=ids)
            ready(lab)
            converged = time.monotonic() - start
            connectivity(lab)
            stage.verify()
            packet_matrix(lab, output / f'down-{label}')
            results.append(dict(fault=label, state='down', convergence_seconds=converged,
                                phase_seconds=time.monotonic()-start))
        finally:
            for link in links:
                lab.cmd(link['spine'], 'ip', 'link', 'set', link['spine_port'], 'up')
        start = time.monotonic()
        lab.wait_routes()
        converged = time.monotonic() - start
        connectivity(lab)
        stage.verify()
        packet_matrix(lab, output / f'restored-{label}')
        results.append(dict(fault=label, state='restored', convergence_seconds=converged,
                            phase_seconds=time.monotonic()-start))
    return results


def trial(intent, digest, backend, output, samples, faults=False, warmup=5, interval=.25):
    output.mkdir()
    lab = Lab(compile_plan(intent))
    stage = Stage(intent, backend)
    result = {'backend': backend, 'intent_sha256': digest, 'passed': False}
    try:
        print(f'START {backend}: gated policy installation', flush=True)
        lab.start(policy_stage=stage, endpoint_macs=endpoint_macs(intent))
        result['endpoint_macs'] = {
            host: json.loads(lab.cmd(host, 'ip', '-j', 'link', 'show', 'eth0'))[0]['address']
            for host in endpoint_macs(intent)}
        if result['endpoint_macs'] != endpoint_macs(intent):
            raise AssertionError('Live endpoint MACs differ from the experiment controls')
        # Prove the initial admission hook left A1 down.
        flags = json.loads(lab.cmd('a1', 'ip', '-j', 'link', 'show', 'eth0'))[0]['flags']
        if 'UP' in flags:
            raise AssertionError('A1 was admitted before explicit verification')
        (output / 'policy.txt').write_text(stage.file.read_text())
        result['install_readback_seconds'] = stage.install_seconds
        result['stage_setup_seconds'] = stage.setup_seconds
        result['compile_seconds'] = stage.compile_seconds
        result['render_seconds'] = stage.render_seconds
        result['prepare_seconds'] = stage.prepare_seconds
        with services(lab):
            start = time.monotonic()
            stage.admit()
            ready(lab)
            result['admission_to_service_seconds'] = time.monotonic() - start
            result['connectivity'] = connectivity(lab)
            print(f'{backend}: connectivity/identity/MTU passed; checking raw packets', flush=True)
            result['packets'] = packet_matrix(lab, output / 'baseline')
            result['drop_packets'] = stage.drop_count()
            if result['drop_packets'] <= 0:
                raise AssertionError('Negative probes did not hit policy drop counters')
            if stage.apply() != []:
                raise AssertionError('Identical reapply must have no writes')
            result['idempotent'] = True
            result['measurements'] = measurements(lab, samples, warmup, interval,
                                                   output / 'measurements.json')
            if faults:
                result['faults'] = fault_tests(lab, stage, output)
            result['policy'] = stage.export()
            # Detect a missing rule and refuse admission; do not silently repair.
            stage.gate()
            if backend == 'openflow':
                stage.ofctl('del-flows', stage.socket, 'cookie=0xc300000a0000/0xffffffffffffffff')
            else:
                lab.cmd('l1', 'nft', 'add', 'rule', 'bridge', 'teras_c3', 'forward', 'counter', 'accept')
            try:
                stage.admit()
            except RuntimeError:
                result['drift_rejected'] = True
            else:
                raise AssertionError('Drift admission was not rejected')
            flags = json.loads(lab.cmd('a1', 'ip', '-j', 'link', 'show', 'eth0'))[0]['flags']
            if 'UP' in flags:
                raise AssertionError('Drift failure admitted A1')
        if read_fabric(lab) != expected_fabric(lab.plan):
            raise AssertionError('C3 altered the fabric')
        result['passed'] = True
        print(f'PASS {backend}: {len(result["packets"])} packet cases, idempotency and drift rejection', flush=True)
        return result
    except BaseException:
        (output / 'error.txt').write_text(traceback.format_exc())
        raise
    finally:
        (output / 'result.json').write_text(json.dumps(result, indent=2))
        lab.close()
        shutil.copytree(lab.temp, output / 'runtime', ignore=shutil.ignore_patterns('*.sock', '*.mgmt', '*.snoop', '*.ctl', '*.vty', 'zserv.api'), dirs_exist_ok=True)
        shutil.rmtree(lab.temp)


def calibration(intent, output):
    output.mkdir()
    lab = Lab(compile_plan(intent))
    try:
        print('CALIBRATION: both service ports, both tenants and both families', flush=True)
        lab.start(endpoint_macs=endpoint_macs(intent))
        with services(lab):
            hosts = {a['id']: a for a in lab.plan['attachments']}
            for source, target in (('a1', 'a2'), ('b1', 'b2')):
                for family in ('ipv4', 'ipv6'):
                    for port in (8080, 8081):
                        if http(lab, source, hosts[target][family], port) != target:
                            raise AssertionError('Unfiltered service calibration failed')
        (output / 'PASS').write_text('Both ports and IP families returned the correct A/B identity.\n')
    finally:
        lab.close()
        shutil.rmtree(lab.temp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=['both', 'openflow', 'nftables'], default='both')
    parser.add_argument('--intent', type=Path, default=ROOT / 'intent/teras-hub.yaml')
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=5, help='paired rounds; alternate order each round')
    parser.add_argument('--samples', type=int, default=10)
    parser.add_argument('--warmup', type=int, default=5, help='untimed requests per family')
    parser.add_argument('--interval', type=float, default=.25, help='fixed request spacing in seconds')
    parser.add_argument('--faults', action='store_true', help='run outage/restoration matrix in first round')
    args = parser.parse_args()
    if (args.rounds < 1 or not 2 <= args.samples <= 1000 or
            not 1 <= args.warmup <= 1000 or not .1 <= args.interval <= 10):
        parser.error('rounds >= 1, samples 2..1000, warmup 1..1000 and interval .1..10 required')
    if os.geteuid() != 0:
        parser.error('Run as root inside the dedicated privileged Linux container')
    args.evidence.mkdir(parents=True, exist_ok=True)
    if any(args.evidence.iterdir()):
        parser.error('Evidence destination must be empty')
    intent, digest = checked_intent(args.intent, args.evidence)
    if args.backend != 'openflow':
        require_nft_bridge()
    versions = subprocess.check_output(['dpkg-query', '-W', 'openvswitch-switch', 'frr', 'mininet', 'nftables'], text=True)
    (args.evidence / 'versions.txt').write_text(versions)
    manifest = dict(intent_sha256=digest, experiment=True, live_recovery=False,
                    kernel=os.uname().release, rounds=args.rounds, samples=args.samples,
                    backend=args.backend, faults=args.faults, packet_suite=2, measurement_suite=2,
                    warmup=args.warmup, interval_seconds=args.interval,
                    endpoint_macs=endpoint_macs(intent),
                    resources={name: (Path('/sys/fs/cgroup') / name).read_text().strip()
                               for name in ('cpu.max', 'memory.max', 'cpuset.cpus.effective')
                               if (Path('/sys/fs/cgroup') / name).exists()},
                    passed=False, trials=[])
    (args.evidence / 'modes.json').write_text(json.dumps({'maintenance': False, 'experiment': True}))
    try:
        calibration(intent, args.evidence / 'calibration')
        for index in range(args.rounds):
            backends = ['nftables', 'openflow'] if index % 2 == 0 else ['openflow', 'nftables']
            if args.backend != 'both':
                backends = [args.backend]
            for backend in backends:
                directory = args.evidence / f'round-{index+1:02}-{backend}'
                result = trial(intent, digest, backend, directory, args.samples,
                               args.faults and index == 0, args.warmup, args.interval)
                manifest['trials'].append({'directory': directory.name, 'backend': backend,
                                           'passed': result['passed']})
                (args.evidence / 'manifest.json').write_text(json.dumps(manifest, indent=2))
        manifest['passed'] = True
        print(f'PASS C3 {len(manifest["trials"])} trials; evidence {args.evidence}', flush=True)
    finally:
        (args.evidence / 'manifest.json').write_text(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
