"""Open C2's Mininet console with the selected C3 policy and services active."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from comparison.backends import Stage
from comparison.environment import require_nft_bridge
from comparison.experiment import endpoint_macs
from comparison.probes import http, ready, services
from comparison.run import ROOT, checked_intent
from topology.c2_lab import Lab
from topology.model import compile_plan


def check_services(lab, stage):
    """Verify service identity, denial and live listeners for both IP families."""
    stage.verify()
    hosts = {a['id']: a for a in lab.plan['attachments']}
    for family in ('ipv4', 'ipv6'):
        address = hosts['a2'][family]
        url = f'[{address}]' if ':' in address else address
        for source, target, port in (('a1', 'a2', 8080), ('a2', 'a2', 8081),
                                     ('b1', 'b2', 8080), ('b1', 'b2', 8081)):
            if http(lab, source, hosts[target][family], port) != target:
                raise AssertionError(f'{source}->{target}:{port} {family} wrong identity')
        before = stage.drop_count()
        proc = lab.nodes['a1'].popen(
            ['curl', '--noproxy', '*', '--connect-timeout', '2', '--max-time', '3',
             '-fsS', f'http://{url}:8081/'], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        try:
            stdout, stderr = proc.communicate(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        if proc.returncode not in (7, 28) or stdout or stage.drop_count() <= before:
            raise AssertionError(f'8081 denial not proved: {proc.returncode} {stdout} {stderr}')
        print(f'PASS {family}: A1->A2:8080 allowed, :8081 blocked with a drop counter; '
              'A2:8081 listener and B1->B2 on both ports work.', flush=True)
    stage.verify()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=('openflow', 'nftables'), default='openflow')
    parser.add_argument('--intent', type=Path, default=ROOT / 'intent/teras-hub.yaml')
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--check-only', action='store_true', help='verify the console setup then close')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Use the dedicated privileged Linux lab container')
    args.evidence.mkdir(parents=True, exist_ok=True)
    if any(args.evidence.iterdir()):
        parser.error('Choose an empty evidence directory')
    intent, _ = checked_intent(args.intent, args.evidence)
    if args.backend == 'nftables':
        require_nft_bridge()
    lab, stage = Lab(compile_plan(intent)), Stage(intent, args.backend)
    try:
        lab.start(policy_stage=stage, endpoint_macs=endpoint_macs(intent))
        with services(lab):
            stage.admit()
            ready(lab)
            check_services(lab, stage)
            (args.evidence / 'state.json').write_text(json.dumps(lab.state(), indent=2))
            if not args.check_only:
                from mininet.cli import CLI

                class Console(CLI):
                    def do_policy(self, line):
                        """Show the selected C3 backend's live policy and counters."""
                        if stage.backend == 'openflow':
                            print(stage.read()['flows'])
                        else:
                            print(lab.cmd('l1', 'nft', 'list', 'table', 'bridge', 'teras_c3'))

                    def do_c3check(self, line):
                        """Repeat IPv4/IPv6 allowed/blocked service checks."""
                        try:
                            check_services(lab, stage)
                        except Exception as error:
                            print(f'FAIL: {error}')

                print(f'C3 {args.backend} is active. Commands: nodes, net, policy, c3check, exit.',
                      flush=True)
                Console(lab.net)
    finally:
        lab.close()
        for path in lab.temp.rglob('*.log'):
            destination = args.evidence / 'daemon-logs' / path.relative_to(lab.temp)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        shutil.rmtree(lab.temp, ignore_errors=True)


if __name__ == '__main__':
    main()
