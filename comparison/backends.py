"""Stage-scoped adapters; all writes occur with A1 gated down.

These local adapters are not the authenticated/locked C4 change service.
"""
import hashlib
import json
import re
import time
from ipaddress import IPv6Address

from comparison.policy import compile_policy


def openflow(entry, ports, priority):
    e = entry
    fields = [f'cookie=0xc300{e.rule:04x}{e.part:04x}', 'table=0',
              f'priority={priority}', f'in_port={ports[e.ingress]}',
              f'dl_src={e.mac}', 'vlan_tci=0x0000/0x1fff']
    if e.protocol == 'arp':
        fields += ['arp', f'arp_spa={e.src}', f'arp_tpa={e.dst}',
                   f'arp_sha={e.mac}', f'arp_op={e.kind}']
    else:
        proto = {'tcp': 'tcp', 'udp': 'udp', 'icmp': 'icmp', 'icmpv6': 'icmp6'}[e.protocol]
        if e.family == 'ipv6' and proto in ('tcp', 'udp'):
            proto += '6'
        fields.append(proto)
        fields += [f'{"ipv6" if e.family == "ipv6" else "nw"}_src={e.src}',
                   f'{"ipv6" if e.family == "ipv6" else "nw"}_dst={e.dst}', 'ip_frag=no']
        if e.sport is not None:
            fields.append(f'tp_src={e.sport}')
        if e.dport is not None:
            fields.append(f'tp_dst={e.dport}')
        if e.kind is not None:
            fields += [f'icmp_type={e.kind}', 'icmp_code=0']
        if e.target:
            fields.append(f'nd_target={e.target}')
        if e.hop:
            fields.append(f'nw_ttl={e.hop}')
    return ','.join(fields) + f',actions=output:{ports[e.egress]}'


def nft_rule(e):
    fields = [f'iifname "{e.ingress}" oifname "{e.egress}"', f'ether saddr {e.mac}']
    if e.protocol == 'arp':
        fields += ['ether type arp', f'arp saddr ip {e.src}', f'arp daddr ip {e.dst}',
                   f'arp saddr ether {e.mac}', f'arp operation {e.kind}']
    else:
        family = 'ip6' if e.family == 'ipv6' else 'ip'
        fields += [f'ether type {"ip6" if family == "ip6" else "ip"}',
                   f'{family} saddr {e.src}', f'{family} daddr {e.dst}',
                   f'meta l4proto {"ipv6-icmp" if e.protocol == "icmpv6" else e.protocol}']
        if e.sport is not None:
            fields.append(f'{e.protocol} sport {e.sport}')
        if e.dport is not None:
            fields.append(f'{e.protocol} dport {e.dport}')
        if e.kind is not None:
            fields += [f'icmpv6 type {e.kind}', 'icmpv6 code 0']
        if e.target:
            # nft 1.0.9 lacks the newer named ND target expression. ICMPv6
            # NS/NA target occupies bits 64..191 of the transport header.
            fields.append(f'@th,64,128 0x{int(IPv6Address(e.target)):032x}')
        if e.hop:
            fields.append(f'ip6 hoplimit {e.hop}')
    return ' '.join(fields) + f' counter accept comment "c3:{e.rule}:{e.part}"'


def nft_normalize(data):
    """Keep ordered match/actions and chain config, exclude transient metadata."""
    if isinstance(data, list):
        return [nft_normalize(x) for x in data
                if not isinstance(x, dict) or 'metainfo' not in x]
    if isinstance(data, dict):
        return {k: ({} if k == 'counter' else nft_normalize(v))
                for k, v in data.items() if k not in ('handle', 'index')}
    return data


class Stage:
    def __init__(self, intent, backend):
        if backend not in ('openflow', 'nftables'):
            raise ValueError('Unknown C3 backend')
        self.intent, self.backend = intent, backend
        self.lab = None
        self.entries = []
        self.expected_nft = None
        self.install_seconds = None
        self.compile_seconds = self.setup_seconds = self.render_seconds = self.prepare_seconds = None

    def gate(self, admitted=False):
        self.lab.cmd('a1', 'ip', 'link', 'set', 'eth0', 'down')
        self.lab.cmd('l1', 'ip', 'link', 'set', 'eth3', 'up' if admitted else 'down')
        if admitted:
            self.lab.cmd('a1', 'ip', 'link', 'set', 'eth0', 'up')

    def ofctl(self, *args, check=True):
        return self.lab.cmd('l1', 'ovs-ofctl', '-O', 'OpenFlow13', '--timeout=10',
                            *args, check=check)

    @property
    def socket(self):
        return f'unix:{self.lab.temp}/l1/br-policy.mgmt'

    def identities(self):
        identities = {}
        for host in ('a1', 'a2'):
            iface = json.loads(self.lab.cmd(host, 'ip', '-j', 'addr', 'show', 'eth0'))[0]
            mac = iface['address']
            local = [a['local'] for a in iface['addr_info'] if a.get('scope') == 'link'
                     and a['family'] == 'inet6']
            if not local:
                octets = bytearray.fromhex(mac.replace(':', ''))
                octets[0] ^= 2
                interface_id = int.from_bytes(octets[:3] + b'\xff\xfe' + octets[3:], 'big')
                local = [str(IPv6Address(int(IPv6Address('fe80::')) | interface_id))]
                self.lab.cmd(host, 'ip', '-6', 'addr', 'add', local[0] + '/64', 'dev', 'eth0')
            identities[host] = dict(mac=mac, linklocal=local[0])
        return identities

    def prepare(self, lab):
        prepare_start = time.monotonic()
        self.lab = lab
        self.gate()
        identities = self.identities()
        compile_start = time.monotonic()
        self.entries = compile_policy(self.intent, identities)
        self.compile_seconds = time.monotonic() - compile_start
        start = time.monotonic()
        try:
            if self.backend == 'openflow':
                lab.ovs('l1', 'set', 'Bridge', 'br-policy', 'fail_mode=secure',
                        'protocols=OpenFlow13')
                self.ports = {p: int(lab.ovs('l1', 'get', 'Interface', p, 'ofport'))
                              for p in ('eth3', 'policy-out')}
                if min(self.ports.values()) <= 0 or len(set(self.ports.values())) != 2:
                    raise RuntimeError('Policy ofports not ready')
                setup_finished = time.monotonic()
                self.file = lab.temp / 'c3.flows'
                self.file.write_text('\n'.join(openflow(e, self.ports, 30000-i)
                                     for i, e in enumerate(self.entries)) +
                                     '\ncookie=0xc300000000000000,table=0,priority=0,actions=drop\n')
                # Deliberately no bundle: the agreed wire protocol is OpenFlow13.
                install_started = time.monotonic()
                self.ofctl('del-flows', self.socket)
                self.ofctl('add-flows', self.socket, self.file)
                # ovs-ofctl completes flow mods with its own barrier. This OVS
                # release has no standalone "barrier" CLI command; diff-flows
                # below opens a readback session after successful completion.
            else:
                # Only this disposable policy bridge is owned by C3.
                if lab.cmd('l1', 'nft', '-j', 'list', 'ruleset').strip() not in ('', '{"nftables": []}'):
                    existing = json.loads(lab.cmd('l1', 'nft', '-j', 'list', 'ruleset'))
                    if any('table' in item for item in existing.get('nftables', [])):
                        raise RuntimeError('Unexpected nftables state in fresh L1')
                lab.ovs('l1', 'del-br', 'br-policy')
                lab.cmd('l1', 'ip', 'link', 'add', 'br-policy', 'type', 'bridge',
                        'stp_state', '0', 'mcast_snooping', '0')
                lab.cmd('l1', 'sysctl', '-qw', 'net.ipv6.conf.br-policy.disable_ipv6=1')
                for port in ('eth3', 'policy-out'):
                    lab.cmd('l1', 'ip', 'link', 'set', port, 'master', 'br-policy')
                lab.cmd('l1', 'ip', 'link', 'set', 'br-policy', 'mtu', '1450', 'up')
                setup_finished = time.monotonic()
                self.file = lab.temp / 'c3.nft'
                self.file.write_text('table bridge teras_c3 {\n chain forward {\n'
                    ' type filter hook forward priority 0; policy drop;\n'
                    ' ether type vlan counter drop comment "c3:tagged"\n'
                    ' ether type 0x88a8 counter drop comment "c3:qinq"\n'
                    ' ether type ip ip frag-off & 0x3fff != 0 counter drop comment "c3:fragment4"\n'
                    ' ether type ip6 frag frag-off != 0 counter drop comment "c3:fragment6"\n'
                    ' ether type ip6 frag more-fragments 1 counter drop comment "c3:fragment6"\n' +
                    '\n'.join(nft_rule(e) for e in self.entries) +
                    '\n counter drop comment "c3:default"\n }\n}\n')
                install_started = time.monotonic()
                lab.cmd('l1', 'nft', '-c', '-f', self.file)
                lab.cmd('l1', 'nft', '-f', self.file)
                self.expected_nft = nft_normalize(self.read()['nftables'])
            self.verify()
            self.install_seconds = time.monotonic() - install_started
            self.setup_seconds = setup_finished - start
            self.render_seconds = install_started - setup_finished
            self.prepare_seconds = time.monotonic() - prepare_start
        except BaseException:
            self.gate()
            raise

    def membership(self):
        ports = self.lab.ovs('l1', 'list-ports', 'br-tenant').split()
        if 'fabric-in' not in ports or 'eth3' in ports or 'policy-out' in ports:
            raise RuntimeError('Policy bypass or missing fabric access')
        if self.lab.ovs('l1', 'get', 'Port', 'fabric-in', 'tag').strip() != '10':
            raise RuntimeError('Wrong tenant access VLAN')
        if self.backend == 'openflow':
            if set(self.lab.ovs('l1', 'list-ports', 'br-policy').split()) != {'eth3', 'policy-out'}:
                raise RuntimeError('Unexpected policy membership')
            if self.lab.ovs('l1', 'get', 'Bridge', 'br-policy', 'fail_mode').strip().strip('"') != 'secure':
                raise RuntimeError('Policy bridge is not secure')
            for port, expected in self.ports.items():
                if int(self.lab.ovs('l1', 'get', 'Interface', port, 'ofport')) != expected:
                    raise RuntimeError('Stale ofport binding')
        else:
            members = json.loads(self.lab.cmd('l1', 'ip', '-j', 'link', 'show', 'master', 'br-policy'))
            if {p['ifname'] for p in members} != {'eth3', 'policy-out'}:
                raise RuntimeError('Unexpected Linux bridge membership')
            tables = [x['table'] for x in json.loads(self.lab.cmd('l1', 'nft', '-j', 'list', 'tables'))['nftables']
                      if 'table' in x]
            if {(x['family'], x['name']) for x in tables} != {('bridge', 'teras_c3')}:
                raise RuntimeError('Interfering nftables table')

    def read(self):
        if self.backend == 'openflow':
            return {'flows': self.ofctl('dump-flows', self.socket)}
        return json.loads(self.lab.cmd('l1', 'nft', '-j', 'list', 'table', 'bridge', 'teras_c3'))

    def diff(self):
        self.membership()
        if self.backend == 'openflow':
            # A diff exit code also rejects drift. Never interpret empty output
            # from a failed subprocess as a successful readback.
            return self.ofctl('diff-flows', self.file, self.socket).strip()
        actual = nft_normalize(self.read()['nftables'])
        return '' if actual == self.expected_nft else 'nftables configuration drift'

    def verify(self):
        delta = self.diff()
        if delta:
            raise RuntimeError(f'C3 readback mismatch: {delta}')
        return True

    def admit(self):
        try:
            self.verify()
            self.gate(True)
        except BaseException:
            self.gate()
            raise

    def apply(self):
        """Idempotent checked rerun. Drift is rejected rather than overwritten."""
        self.verify()
        return []

    def export(self):
        self.verify()
        semantic = [e.mapping() for e in self.entries]
        return {'backend': self.backend, 'entries': semantic,
                'revision': hashlib.sha256(json.dumps(semantic, sort_keys=True).encode()).hexdigest(),
                'observed': self.read()}

    def drop_count(self):
        data = self.read()
        if self.backend == 'openflow':
            for line in data['flows'].splitlines():
                if 'priority=0 ' in line or 'priority=0,' in line:
                    return int(re.search(r'n_packets=(\d+)', line).group(1))
            raise RuntimeError('Missing default drop counter')
        count = 0
        for row in data['nftables']:
            rule = row.get('rule', {})
            if rule.get('comment') in ('c3:default', 'c3:tagged', 'c3:qinq', 'c3:fragment4', 'c3:fragment6'):
                count += sum(x['counter']['packets'] for x in rule['expr'] if 'counter' in x)
        return count
