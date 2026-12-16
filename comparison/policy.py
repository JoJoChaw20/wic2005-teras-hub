"""One backend-neutral expansion of the checked C1 policy.

ND exceptions belong to logical rules 34/35. They are constrained to the two
declared endpoints, including their observed link-local addresses and MACs.
"""
from dataclasses import asdict, dataclass
from ipaddress import IPv6Address, ip_address


@dataclass(frozen=True)
class Entry:
    rule: int
    part: int
    ingress: str
    egress: str
    family: str
    protocol: str
    src: str
    dst: str
    mac: str
    sport: int | None = None
    dport: int | None = None
    kind: int | None = None
    target: str | None = None
    hop: int | None = None

    def mapping(self):
        return asdict(self)


def multicast(address):
    return str(IPv6Address(int(IPv6Address('ff02::1:ff00:0')) |
                           (int(IPv6Address(address)) & 0xffffff)))


def compile_policy(intent, identities):
    policy = intent['policy']
    if policy['stage'] != 'a1' or policy['default_action'] != 'drop':
        raise ValueError('C3 supports only the default-drop A1 stage')
    hosts = {a['id']: a for a in intent['attachments']}
    if any(hosts[n]['leaf'] != leaf or hosts[n]['port'] != 'eth3'
           for n, leaf in (('a1', 'l1'), ('a2', 'l2'))):
        raise ValueError('C3 supports the existing L1/A1 and L2/A2 attachments only')
    tenant = next(t for t in intent['tenants'] if t['id'] == hosts['a1']['tenant'])
    if tenant['vlan'] != 10:
        raise ValueError('C3 supports the existing VLAN 10 stage only')
    rules = policy['rules']
    if len({r['id'] for r in rules}) != len(rules) or len(rules) > 100:
        raise ValueError('Duplicate IDs or too many rules')
    result = []
    for rule in rules:
        if rule['action'] != 'allow' or {rule['src'], rule['dst']} != {'a1', 'a2'}:
            raise ValueError('Unsupported policy endpoint or action')
        if rule['family'] not in ('ipv4', 'ipv6'):
            raise ValueError('Unsupported family')
        src, dst = hosts[rule['src']], hosts[rule['dst']]
        if src['tenant'] != dst['tenant']:
            raise ValueError('Cross-tenant policy')
        forward = src['id'] == 'a1'
        common = dict(rule=rule['id'], ingress='eth3' if forward else 'policy-out',
                      egress='policy-out' if forward else 'eth3', family=rule['family'],
                      protocol=rule['protocol'], src=src[rule['family']],
                      dst=dst[rule['family']], mac=identities[src['id']]['mac'])
        if rule['protocol'] not in ('tcp', 'udp', 'arp', 'icmp', 'icmpv6'):
            raise ValueError('Unsupported protocol')
        if ((rule['protocol'] in ('arp', 'icmp') and rule['family'] != 'ipv4') or
                (rule['protocol'] == 'icmpv6' and rule['family'] != 'ipv6')):
            raise ValueError('Protocol/family mismatch')
        for field in ('src_port', 'dst_port'):
            if field in rule and (rule['protocol'] not in ('tcp', 'udp') or
                                  type(rule[field]) is not int or not 1 <= rule[field] <= 65535):
                raise ValueError('Unsupported transport port')
        # Endpoint identity is sourced from validated intent, never a DNS lookup.
        for address in (common['src'], common['dst']):
            ip_address(address)
        parts = []
        if rule['protocol'] == 'icmpv6':
            # Echo is unicast. ND has its own target, destination and source rules.
            parts.extend([dict(kind=128), dict(kind=129)])
            src_ips = [src['ipv6'], identities[src['id']]['linklocal']]
            dst_ips = [dst['ipv6'], identities[dst['id']]['linklocal']]
            for source in src_ips:
                for target in dst_ips:
                    for destination in (target, multicast(target)):
                        parts.append(dict(kind=135, src=source, dst=destination,
                                          target=target, hop=255))
                for destination in dst_ips + ['ff02::1']:
                    parts.append(dict(kind=136, src=source, dst=destination,
                                      target=source, hop=255))
            for target in src_ips:
                parts.append(dict(kind=135, src='::', dst=multicast(target),
                                  target=target, hop=255))
        elif rule['protocol'] == 'arp':
            parts.extend([dict(kind=1), dict(kind=2)])
        else:
            parts.append(dict(sport=rule.get('src_port'), dport=rule.get('dst_port')))
        for part, extra in enumerate(parts):
            result.append(Entry(**(common | extra | {'part': part})))
    return result


def check_supported(intent):
    """Pure adapter preflight, before even creating a fabric namespace."""
    return compile_policy(intent, {
        'a1': {'mac': '02:00:00:00:00:01', 'linklocal': 'fe80::1'},
        'a2': {'mac': '02:00:00:00:00:02', 'linklocal': 'fe80::2'},
    })
