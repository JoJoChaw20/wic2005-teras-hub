"""Fail early on missing kernel features; user-space packages are insufficient."""
import subprocess
import gzip
from pathlib import Path


def require_nft_bridge():
    # The namespace and probe table disappear when this process exits. No host
    # firewall table or running lab is inspected or modified.
    result = subprocess.run(['unshare', '--net', 'nft', 'add', 'table', 'bridge',
                             'teras_c3_capability_probe'], capture_output=True,
                            text=True, timeout=10)
    if result.returncode:
        raise RuntimeError('This kernel cannot create an nftables bridge table. '
            'Use a Linux VM/host with CONFIG_NF_TABLES_BRIDGE and its modules. '
            'Installing nftables alone cannot add kernel support. '
            f'Probe diagnostic: {result.stderr.strip()}')


if __name__ == '__main__':
    if Path('/proc/config.gz').exists():
        for line in gzip.open('/proc/config.gz', 'rt'):
            if any(key in line for key in ('CONFIG_NF_TABLES', 'CONFIG_NFT_', 'CONFIG_BRIDGE_NETFILTER')):
                print(line.strip(), flush=True)
    require_nft_bridge()
    print('PASS nftables bridge-family capability')
