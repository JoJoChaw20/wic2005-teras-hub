"""Explicit repeatable C3 inputs; these do not amend the C1 address schema."""
import re


def endpoint_macs(intent):
    return {name: f'02:00:00:03:00:{index:02x}' for index, name in
            enumerate(sorted(a['id'] for a in intent['attachments']), start=1)}


def ping_summary(text):
    counts = re.search(r'(\d+) packets transmitted, (\d+) received,.*?'
                       r'([\d.]+)% packet loss', text)
    rtt = re.search(r'(?:rtt|round-trip) min/avg/max/(?:mdev|stddev) = '
                    r'([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms', text)
    if not counts or not rtt:
        raise ValueError('Missing packet-count or RTT measurement')
    sent, received = map(int, counts.groups()[:2])
    loss = float(counts.group(3))
    if not sent or not 0 <= received <= sent or not 0 <= loss <= 100:
        raise ValueError('Invalid ping measurement')
    return dict(transmitted=sent, received=received, packet_loss_percent=loss,
                **dict(zip(('rtt_min_ms', 'rtt_mean_ms', 'rtt_max_ms', 'rtt_mdev_ms'),
                           map(float, rtt.groups()))))
