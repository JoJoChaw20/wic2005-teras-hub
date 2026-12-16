"""Independent, standard-library validation of saved C3 packet evidence."""
import argparse
import json
from pathlib import Path
import re
import struct
import math

from comparison.experiment import ping_summary


def read(path):
    return json.loads(path.read_text())


def frames(path):
    data = path.read_bytes()
    endian = {b'\xd4\xc3\xb2\xa1': '<', b'\xa1\xb2\xc3\xd4': '>'}.get(data[:4])
    if not endian or len(data) < 24:
        raise ValueError(f'Invalid classic PCAP: {path}')
    result, position = [], 24
    while position < len(data):
        if position + 16 > len(data):
            raise ValueError(f'Truncated packet header: {path}')
        captured, original = struct.unpack_from(endian + 'II', data, position + 8)
        position += 16
        if captured != original or position + captured > len(data):
            raise ValueError(f'Truncated packet: {path}')
        result.append(data[position:position+captured])
        position += captured
    stats = read(path.with_name('capture.json'))[path.stem]
    counts = re.search(r'^(\d+) packets? captured\n(\d+) packets? received by filter\n'
                       r'(\d+) packets? dropped by kernel$', stats['stats'], re.M)
    if (not counts or stats['exit'] != 0 or
            tuple(map(int, counts.groups())) != (len(result), len(result), 0)):
        raise ValueError(f'Incomplete or unreliable capture: {path}: {stats}')
    return result


def check_matrix(directory, expected_count=120):
    packets = {p.stem: frames(p) for p in directory.glob('*.pcap')}
    cases = read(directory / 'checks.json')
    if (len(packets) != 7 or len(cases) != expected_count or
            len({c['name'] for c in cases}) != len(cases) or
            len({c['marker'] for c in cases}) != len(cases)):
        raise ValueError(f'Missing receivers/cases: {directory}')
    for case in cases:
        marker = case['marker'].encode()
        sent = sum(marker in p for p in packets[case['source']])
        received = sum(marker in p for p in packets[case['target']])
        if (sent != case['sent'] or received != case['received'] or sent < 2 or
                not case['passed'] or
                (received < 2 if case['allowed'] else received != 0)):
            raise ValueError(f'Packet evidence mismatch: {directory}/{case["name"]}')
    # Every receiver must have a positive delivery control in both families.
    for target in packets:
        for version in (4, 6):
            if not any(c['target'] == target and c['allowed'] and
                       c['name'].endswith(f'-v{version}') for c in cases):
                raise ValueError(f'Uncalibrated receiver {target} IPv{version}')
    return len(cases)


def check(directory, minimum_rounds=5, allow_single_backend=False):
    manifest = read(directory / 'manifest.json')
    for required in ('calibration/PASS', 'intent.yaml', 'versions.txt', 'modes.json'):
        if not (directory / required).is_file():
            raise ValueError(f'Missing run prerequisite evidence: {required}')
    if (manifest['passed'] is not True or manifest['live_recovery'] is not False or
            manifest['experiment'] is not True or manifest['rounds'] < minimum_rounds):
        raise ValueError('Incomplete run or insufficient paired rounds')
    trials = manifest['trials']
    suite = manifest.get('packet_suite', 1)
    if suite not in (1, 2):
        raise ValueError('Unknown packet suite')
    expected_count = {1: 120, 2: 122}[suite]
    selected = manifest.get('backend', 'both')
    if selected != 'both' and not allow_single_backend:
        raise ValueError('Single-backend run is not a completed C3 comparison')
    width = 2 if selected == 'both' else 1
    if len(trials) != width * manifest['rounds']:
        raise ValueError('Expected both backends in every paired round')
    total = 0
    for index in range(manifest['rounds']):
        expected = ['nftables', 'openflow'] if index % 2 == 0 else ['openflow', 'nftables']
        if selected != 'both':
            expected = [selected]
        if [t['backend'] for t in trials[width*index:width*(index+1)]] != expected:
            raise ValueError('Trial order is not balanced')
    for trial in trials:
        root = directory / trial['directory']
        result = read(root / 'result.json')
        if (result['passed'] is not True or not result['idempotent'] or
                not result['drift_rejected'] or result['drop_packets'] <= 0 or
                result['intent_sha256'] != manifest['intent_sha256']):
            raise ValueError(f'Invalid trial: {root}')
        if manifest.get('measurement_suite', 1) >= 2:
            measurement = result['measurements']
            if (result['endpoint_macs'] != manifest['endpoint_macs'] or
                    measurement.get('passed') is not True or
                    measurement['warmup_requests_per_family'] != manifest['warmup'] or
                    measurement['request_interval_seconds'] != manifest['interval_seconds'] or
                    measurement['request_window_seconds_per_family'] != manifest['samples'] * manifest['interval_seconds']):
                raise ValueError(f'Inconsistent experiment controls: {root}')
            for family in ('4', '6'):
                rows = measurement['http_samples'][family]
                if len(rows) != manifest['samples']:
                    raise ValueError('Missing timed request samples')
                for index, sample in enumerate(rows):
                    if (sample['source_port'] != 20000 + int(family)*1000 + index or
                            sample['scheduled_offset_seconds'] != index*manifest['interval_seconds'] or
                            not 0 <= sample['lateness_seconds'] < manifest['interval_seconds'] or
                            not all(math.isfinite(sample[key]) and sample[key] >= 0
                                    for key in ('curl_seconds', 'wall_seconds'))):
                        raise ValueError('Invalid or inconsistent request schedule')
                if (measurement['ping_summary'][family] != ping_summary(measurement['ping'][family]) or
                        measurement['http_seconds'][family] != [r['wall_seconds'] for r in rows] or
                        measurement['http_curl_seconds'][family] != [r['curl_seconds'] for r in rows]):
                    raise ValueError('Measurement summary differs from raw observations')
        total += check_matrix(root / 'baseline', expected_count)
        if manifest.get('faults') and trial in trials[:width] and 'faults' not in result:
            raise ValueError('Missing requested failure checks')
        if 'faults' in result:
            if len(result['faults']) != 6:
                raise ValueError('Missing outage/restoration phase')
            for fault in result['faults']:
                total += check_matrix(root / f'{fault["state"]}-{fault["fault"]}', expected_count)
    print(f'PASS C3 {len(trials)} trials, {total} independently checked packet cases')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--minimum-rounds', type=int, default=5)
    parser.add_argument('--allow-single-backend', action='store_true',
                        help='validate a diagnostic run, not a completed comparison')
    args = parser.parse_args()
    check(args.directory, args.minimum_rounds, args.allow_single_backend)


if __name__ == '__main__':
    main()
