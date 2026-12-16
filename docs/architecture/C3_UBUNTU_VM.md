# Dedicated Ubuntu VM for C3

Prepared on 16 December 2026. **Current state: provisioning and C3 paired validation completed.** Ubuntu boots, pinned-key SSH works, Docker Engine is installed, and the nftables bridge-table probe passes. The fresh capture-fix run passed 10 trials and 2,684 independently checked packet cases; [run 04](../../evidence/c3/run-04/README.md) contains the archived results and C2 regression. Docker Desktop was stopped with the user's explicit permission. The earlier VM run with a capture-count mismatch remains diagnostic.

The first boot used 2 virtual CPUs and 2 GB RAM. It stalled in early initramfs/driver startup with abnormal clock/RAID6 benchmark output; VirtualBox logged its Hyper-V compatibility execution mode. The original serial output is preserved in `.cache/ubuntu-vm/serial-firstboot.log`. After memory became available, a one-CPU, 1 GB retry booted Ubuntu 24.04.5 with kernel `6.8.0-155-generic`; the root filesystem expanded to approximately 29 GB. The initial stall's root cause is not yet established; Windows virtualization/security settings were not changed.

| Setting | Value |
|---|---|
| Hypervisor | Existing VirtualBox 7.1.8 installation |
| VM name | `Teras-C3-Ubuntu24` |
| Guest | Official Ubuntu Server 24.04 amd64 cloud appliance, released build 20261213 |
| Current CPUs / RAM | 1 / 1024 MB; booted, provisioning complete |
| Disk | New dynamically allocated VDI, expanded to 30 GB |
| Networking | NAT; SSH forward bound only to host `127.0.0.1:2223` |
| Login | `c3`, SSH key authentication; no password login configured |

The [official Ubuntu appliance listing](https://cloud-images.ubuntu.com/releases/noble/release/) provided the OVA. The downloaded file matched published SHA-256 `8245a6c648307366cec85a0df8bbdf68bb47c086e2996bd4aa3ce6ca8b8e49a3` before import. [NoCloud provisioning](https://docs.cloud-init.io/en/latest/reference/datasources/nocloud.html) uses an attached `CIDATA` ISO with the public SSH key and bootstrap script.

## Local files and first boot

All VM artifacts are in the Git-ignored `.cache/ubuntu-vm/` directory. **Keep this directory while using the VM: it contains the registered VM disk and private SSH key, not just disposable downloads.** Do not commit its contents or share the private key.

- `machines/Teras-C3-Ubuntu24/`: VM settings and disk.
- `seed.iso`, `prepare_seed.py`: first-boot provisioning media and its generator.
- `teras_c3_ed25519`: local private SSH key; only its public key is included in the guest seed.
- `teras-c3-dev.tar`, `c3-image-id.txt`: exported tested Docker image and identity.
- `project.tar.gz`, `project-files.json`, `project.sha256`: snapshot of current tracked/untracked source, honoring Git ignores and excluding Git metadata. This includes the uncommitted C3 changes; cloning remote `main` alone would omit them.
- `boot.ps1`: starts only this VM after a Windows available-memory check requiring the configured guest RAM plus a 768 MB host reserve. Free approximately 3–4 GB before continuing, so the VM can be returned to a comfortable 2 GB allocation rather than relying on the smallest bootstrap configuration.
- `serial.log`: configured first-boot serial-console log, created when the VM starts.

After freeing memory, run from the repository root:

```powershell
& .cache/ubuntu-vm/boot.ps1
```

Provisioning completed: nftables and matching kernel extra modules are installed; isolated bridge-table creation succeeds; Docker Engine is installed from its official Ubuntu repository. [Docker installation reference](https://docs.docker.com/engine/install/ubuntu/). The initial bootstrap incorrectly required a module literally named `nf_tables_bridge`; removing that module-name assumption allowed the actual bridge-family capability probe to pass. The completion marker is `/var/lib/teras-c3-bootstrap.done`, with log `/var/log/teras-c3-bootstrap.log`.

VirtualBox host-resolver mode alone did not restore DNS. `sudo resolvectl dns enp0s3 1.1.1.1 8.8.8.8` restored lookups and package downloads. `/etc/netplan/60-c3-dns.yaml` now preserves these nameservers with DHCP DNS disabled for `c3nic`; `netplan generate` validated the merged configuration. Networking was not restarted during measurements, so persistence across an actual reboot remains untested.

SSH identity/access, disk growth, source archive hash and loaded image ID have been checked. Both backends use the same loaded image `sha256:13e3e90c39b80eecb88c49eff58cfd6642b3efaf1e34110a482109baa0d85a79`. The fresh capture-fix source is `/home/c3/lab/project-capture-fix`; evidence and logs are in `/home/c3/lab/evidence-capture-fix`. Container `teras-c3-capture-fix` runs independently of SSH. Its run log and exit state must be inspected before claiming success. Do not combine Windows/WSL OpenFlow timing with VM nftables timing as paired evidence.

The VM uses its own Linux kernel; this setup does not replace the WSL kernel, change `.wslconfig`, or alter ADR-003's nftables-bridge/OpenFlow choice. Five paired rounds and the measured recommendation are complete. Later managed deployment through C4/C5/C6 remains team integration work.
