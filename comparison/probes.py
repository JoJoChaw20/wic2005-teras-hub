"""Identified services and independent receiver-capture checks for both modes."""
import json
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager

from topology.verify import capture, ping
from comparison.experiment import ping_summary

HTTP = '''
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
import socket, sys
address = sys.argv[3] if len(sys.argv) == 4 else None
class Server(HTTPServer if address else ThreadingHTTPServer):
    address_family = socket.AF_INET if address and ':' not in address else socket.AF_INET6
    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, int(address is not None))
        super().server_bind()
    def get_request(self):
        conn, peer = super().get_request()
        if address:
            conn.settimeout(1)
        return conn, peer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(sys.argv[1].encode())
    def log_message(self, *args): pass
with Server((address or '::', int(sys.argv[2])), Handler) as server:
    print('ready', flush=True)
    server.serve_forever()
'''


def http(lab, source, address, port=8080):
    host = f'[{address}]' if ':' in address else address
    return lab.cmd(source, 'curl', '--noproxy', '*', '--max-time', '2', '-fsS',
                   f'http://{host}:{port}/')


def listener_ready(log):
    with log.open('rb') as stream:
        return stream.read(6) == b'ready\n'


@contextmanager
def services(lab):
    for host in ('a2', 'b2'):
        if lab.cmd(host, 'ss', '-H', '-ltn', 'sport = :8080 or sport = :8081').strip():
            raise RuntimeError(f'{host} already has a listener on TCP 8080 or 8081. '
                               'Run temporary traffic verification in a separate lab without monitoring.')
    processes = []
    logs = []
    hosts = {a['id']: a for a in lab.plan['attachments']}
    try:
        for host in ('a2', 'b2'):
            for port in (8080, 8081):
                log = lab.temp / f'{host}-{port}.log'
                proc = lab.spawn(host, [sys.executable, '-c', HTTP, host, str(port)], log)
                processes.append(proc)
                logs.append(log)
        deadline = time.monotonic() + 10
        while True:
            if any(p.poll() is not None for p in processes):
                raise RuntimeError('Temporary service exited before readiness')
            try:
                if not all(listener_ready(log) for log in logs):
                    raise RuntimeError('Temporary services are not ready')
                for host in ('a2', 'b2'):
                    for port in (8080, 8081):
                        for family in ('ipv4', 'ipv6'):
                            if http(lab, host, hosts[host][family], port) != host:
                                raise RuntimeError('Service identity mismatch')
                break
            except RuntimeError:
                if time.monotonic() >= deadline or any(p.poll() is not None for p in processes):
                    raise
                time.sleep(.2)
        yield
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)


def ready(lab):
    hosts = {a['id']: a for a in lab.plan['attachments']}
    deadline = time.monotonic() + 12
    while True:
        try:
            for family in ('ipv4', 'ipv6'):
                if http(lab, 'a1', hosts['a2'][family]) != 'a2':
                    raise RuntimeError('Wrong tenant identity')
            return
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.2)


def connectivity(lab):
    hosts = {a['id']: a for a in lab.plan['attachments']}
    results = []
    for name in ('a1', 'a2'):
        lab.cmd(name, 'ip', 'neigh', 'flush', 'dev', 'eth0')
        lab.cmd(name, 'ip', '-6', 'neigh', 'flush', 'dev', 'eth0')
    ready(lab)
    for src, a in hosts.items():
        for dst, b in hosts.items():
            if src != dst and a['tenant'] == b['tenant']:
                for version in (4, 6):
                    ok, detail = ping(lab, src, b[f'ipv{version}'], version)
                    if not ok:
                        raise AssertionError(f'{src}->{dst} IPv{version}: {detail}')
                    results.append(f'{src}->{dst}/ipv{version}')
    for source, dest in (('a1', 'a2'), ('b1', 'b2')):
        for family in ('ipv4', 'ipv6'):
            if http(lab, source, hosts[dest][family]) != dest:
                raise AssertionError('Overlapping endpoint identity mismatch')
    for v, size in ((4, 1422), (6, 1402)):
        if not ping(lab, 'a1', hosts['a2'][f'ipv{v}'], v, size)[0]:
            raise AssertionError('1450-byte MTU probe failed')
    return results


def packet_matrix(lab, directory):
    """Keep failed capture attempts; only complete captures can prove denial."""
    from comparison.evidence import check_matrix
    attempts = directory.with_name(directory.name + '-capture-attempts')
    for index in range(3):
        attempt = attempts / f'attempt-{index + 1:02}'
        try:
            result = _packet_matrix(lab, attempt)
        except ValueError as error:
            # Retry collection, never a policy assertion or a kernel drop.
            if 'Incomplete or unreliable capture:' not in str(error):
                raise
            (attempt / 'capture-error.txt').write_text(str(error) + '\n')
            if index == 2:
                raise
            continue
        check_matrix(attempt, len(result))
        shutil.copytree(attempt, directory)
        return result


def _packet_matrix(lab, directory):
    """Every negative has an observed sender and a separately calibrated receiver."""
    from scapy.all import (ARP, Dot1Q, Ether, ICMP, IP, IPv6, IPv6ExtHdrFragment,
                           IPv6ExtHdrHopByHop, ICMPv6EchoRequest, ICMPv6ND_NS,
                           ICMPv6ND_RA, Raw, TCP, UDP)
    hosts = {a['id']: a for a in lab.plan['attachments']}
    macs = {n: json.loads(lab.cmd(n, 'ip', '-j', 'link', 'show', 'eth0'))[0]['address']
            for n in hosts}
    for family in ('ipv4', 'ipv6'):
        if http(lab, 'a2', hosts['a2'][family], 8081) != 'a2':
            raise AssertionError('Denied-service listener calibration failed')
    cases = []
    token = f'C3-{time.monotonic_ns()}-'

    def add(name, src, dst, packet, allowed):
        marker = (token + str(len(cases)) + '/END').encode()
        cases.append(dict(name=name, source=src, target=dst, allowed=allowed,
                          marker=marker, frame=bytes(packet / Raw(marker)).hex()))

    for src, dst in (('a1', 'a2'), ('a2', 'a1')):
        ethernet = Ether(src=macs[src], dst=macs[dst])
        for version, layer in ((4, IP), (6, IPv6)):
            ip = layer(src=hosts[src][f'ipv{version}'], dst=hosts[dst][f'ipv{version}'])
            transport = TCP(sport=42000, dport=8080) if src == 'a1' else TCP(sport=8080, dport=42000)
            add(f'allow-{src}-tcp{version}', src, dst, ethernet / ip / transport, True)
            add(f'block-{src}-8081-v{version}', src, dst,
                ethernet / ip / TCP(sport=42000, dport=8081), False)
            add(f'block-{src}-udp-v{version}', src, dst,
                ethernet / ip / UDP(sport=42000, dport=8080), False)
            spoof = ip.copy()
            spoof.src = '10.3.1.99' if version == 4 else 'fd00:4903:1::99'
            add(f'block-{src}-spoof-v{version}', src, dst, ethernet / spoof / transport, False)
            wrong_direction = layer(src=ip.dst, dst=ip.src)
            add(f'block-{src}-wrong-ingress-v{version}', src, dst,
                ethernet / wrong_direction / transport, False)
            add(f'block-{src}-tag-v{version}', src, dst,
                ethernet / Dot1Q(vlan=10) / ip / transport, False)
            fragment = (IP(src=ip.src, dst=ip.dst, flags='MF') if version == 4
                        else ip / IPv6ExtHdrFragment(m=1))
            add(f'block-{src}-fragment-v{version}', src, dst, ethernet / fragment / transport, False)
            if version == 6:
                add(f'allow-{src}-hopopts', src, dst,
                    ethernet / ip / IPv6ExtHdrHopByHop() / transport, True)
                # RFC 6946 atomic fragments have neither offset nor more flag.
                # Both adapters treat them like unfragmented traffic, while
                # rejecting packets that need fragment reassembly.
                add(f'allow-{src}-atomic-v6', src, dst,
                    ethernet / ip / IPv6ExtHdrFragment(offset=0, m=0) / transport, True)
        add(f'block-{src}-foreign-arp', src, dst,
            ethernet / ARP(op=1, hwsrc=macs[src], psrc='10.3.1.99', pdst=hosts[dst]['ipv4']), False)
        ip6 = IPv6(src=hosts[src]['ipv6'], dst=hosts[dst]['ipv6'], hlim=255)
        add(f'block-{src}-ra', src, dst, ethernet / ip6 / ICMPv6ND_RA(), False)
        add(f'block-{src}-foreign-nd', src, dst,
            ethernet / ip6 / ICMPv6ND_NS(tgt='fd00:4903:1::99'), False)
    # Every endpoint is calibrated with permitted same-tenant ICMP before negatives.
    for src, a in hosts.items():
        for dst, b in hosts.items():
            if src == dst:
                continue
            for version, layer, icmp in ((4, IP, ICMP), (6, IPv6, ICMPv6EchoRequest)):
                packet = (Ether(src=macs[src], dst=macs[dst]) /
                          layer(src=a[f'ipv{version}'], dst=b[f'ipv{version}']) / icmp())
                add(f'tenant-{src}-{dst}-v{version}', src, dst, packet, a['tenant'] == b['tenant'])
    with capture(lab, hosts, directory, 'eth0',
                 'arp or ip or ip6 or ether proto 0x8100 or ether proto 0x88a8') as paths:
        for source in hosts:
            frames = [c['frame'] for c in cases if c['source'] == source]
            if frames:
                lab.cmd(source, sys.executable, '-c',
                        'import json,sys; from scapy.all import Ether,sendp; '
                        'sendp([Ether(bytes.fromhex(x)) for x in json.loads(sys.argv[1])],'
                        'iface="eth0",count=2,inter=.01,verbose=False)', json.dumps(frames))
        # Allow asynchronous replies and tcpdump readers to settle on small VMs.
        time.sleep(2)
    from comparison.evidence import frames as checked_frames
    observed = {}
    for host, path in paths.items():
        observed[host] = checked_frames(path)
    results = []
    for case in cases:
        sent = sum(case['marker'] in p for p in observed[case['source']])
        received = sum(case['marker'] in p for p in observed[case['target']])
        # The final separator avoids marker-prefix collisions (e.g. 1 and 10).
        ok = sent >= 2 and (received >= 2 if case['allowed'] else received == 0)
        row = {k: v for k, v in case.items() if k not in ('marker', 'frame')}
        row.update(marker=case['marker'].decode(), sent=sent, received=received, passed=ok)
        results.append(row)
    (directory / 'checks.json').write_text(json.dumps(results, indent=2))
    failed = [r for r in results if not r['passed']]
    if failed:
        raise AssertionError(f'Packet matrix failed: {failed}')
    for family in ('ipv4', 'ipv6'):
        if http(lab, 'a2', hosts['a2'][family], 8081) != 'a2':
            raise AssertionError('Denied-service listener stopped during test')
    return results


def measurements(lab, samples, warmup=5, interval=.25, output=None):
    hosts = {a['id']: a for a in lab.plan['attachments']}
    # Warm-up and captures are outside the timed request loop.
    ready(lab)
    result = {'http_seconds': {}, 'http_curl_seconds': {}, 'http_samples': {},
              'ping': {}, 'ping_summary': {}, 'warmup_requests_per_family': warmup,
              'request_interval_seconds': interval,
              'request_window_seconds_per_family': samples * interval, 'passed': False}

    def request(address, port):
        target = f'[{address}]' if ':' in address else address
        start = time.monotonic()
        response = lab.cmd('a1', 'curl', '--noproxy', '*', '--max-time', '2', '-fsS',
                           '--local-port', str(port), '--write-out', '\n%{time_total}',
                           f'http://{target}:8080/')
        body, elapsed = response.rsplit('\n', 1)
        if body != 'a2':
            raise AssertionError('Timed request returned wrong identity')
        return time.monotonic() - start, float(elapsed)

    try:
        for version in (4, 6):
            family = str(version)
            address = hosts['a2'][f'ipv{version}']
            for i in range(warmup):
                request(address, 18000 + version * 100 + i)
            rows = result['http_samples'][family] = []
            result['http_seconds'][family] = []
            result['http_curl_seconds'][family] = []
            window_start = time.monotonic()
            for i in range(samples):
                scheduled = window_start + i * interval
                time.sleep(max(0, scheduled - time.monotonic()))
                started = time.monotonic()
                # Fixed per-family source ports are outside the default Linux
                # ephemeral range and identical across fresh backend trials.
                source_port = 20000 + version * 1000 + i
                wall, curl = request(address, source_port)
                row = dict(index=i, source_port=source_port, wall_seconds=wall,
                           curl_seconds=curl, scheduled_offset_seconds=i * interval,
                           actual_offset_seconds=started-window_start,
                           lateness_seconds=max(0, started-scheduled))
                rows.append(row)
                result['http_seconds'][family].append(wall)
                result['http_curl_seconds'][family].append(curl)
                if row['lateness_seconds'] >= interval or time.monotonic() > window_start + samples*interval:
                    raise RuntimeError('Request schedule overrun; trial is not a comparable workload')
            time.sleep(max(0, window_start + samples*interval - time.monotonic()))
            ok, text = ping(lab, 'a1', address, version, count=samples)
            result['ping'][family] = text
            result['ping_summary'][family] = ping_summary(text)
            if not ok:
                raise AssertionError(text)
        result['passed'] = True
        return result
    finally:
        # Preserve partial samples if a generator deadline or service check fails.
        if output is not None:
            output.write_text(json.dumps(result, indent=2))
