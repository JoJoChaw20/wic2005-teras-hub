"""Produce descriptive results from completed trials, without discarding failures."""
import argparse
import csv
import json
from pathlib import Path
import statistics


def summarize(directory):
    manifest = json.loads((directory / 'manifest.json').read_text())
    if not manifest['passed']:
        raise ValueError('Refuse to summarize an incomplete run as successful')
    rows = []
    for trial in manifest['trials']:
        result = json.loads((directory / trial['directory'] / 'result.json').read_text())
        if not result['passed']:
            raise ValueError('Failed trial')
        row = dict(trial=trial['directory'], backend=result['backend'],
                   install_readback_s=result['install_readback_seconds'],
                   admission_to_service_s=result['admission_to_service_seconds'])
        if manifest.get('measurement_suite', 1) >= 2:
            row.update(compile_s=result['compile_seconds'],
                       stage_setup_s=result['stage_setup_seconds'],
                       render_s=result['render_seconds'], prepare_s=result['prepare_seconds'])
        for version in ('4', '6'):
            row[f'http_ipv{version}_median_s'] = statistics.median(
                result['measurements']['http_seconds'][version])
            if 'http_curl_seconds' in result['measurements']:
                row[f'curl_ipv{version}_median_s'] = statistics.median(
                    result['measurements']['http_curl_seconds'][version])
                summary = result['measurements']['ping_summary'][version]
                row[f'ping_ipv{version}_mean_ms'] = summary['rtt_mean_ms']
                row[f'ping_ipv{version}_loss_percent'] = summary['packet_loss_percent']
        rows.append(row)
    with (directory / 'comparison.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    scope = ('Paired descriptive comparison; assess correctness and upkeep alongside these metrics.'
             if manifest.get('backend', 'both') == 'both' and manifest['rounds'] >= 5 else
             'Diagnostic results only: this is not a completed two-backend comparison.')
    lines = [scope, '', '| Backend | Metric | Trials | Min | Median | Max |',
             '|---|---|---:|---:|---:|---:|']
    for backend in ('nftables', 'openflow'):
        for metric in list(rows[0])[2:]:
            values = [r[metric] for r in rows if r['backend'] == backend]
            if values:
                lines.append(f'| {backend} | {metric} | {len(values)} | {min(values):.6f} | '
                             f'{statistics.median(values):.6f} | {max(values):.6f} |')
    (directory / 'comparison.md').write_text('\n'.join(lines) + '\n\n'
        'Units are in metric names: seconds (_s), milliseconds (_ms), or percent. '
        'HTTP request wall time includes curl process and namespace command overhead; '
        'curl time_total excludes process startup. '
        'Admission includes link-up, neighbour discovery/DAD and readiness polling. '
        'These are descriptive lab results, not hardware benchmarks or proof of superiority.\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    summarize(parser.parse_args().directory)
