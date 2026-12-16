# Manually test C1–C3 from PowerShell

C3 runs as a Mininet network inside a dedicated container in the Ubuntu VM. Open it in a terminal using the prepared launcher. The existing [design diagram](design-review/teras-hub-topology.png) is a historical plan: its status text and C4/C5/C6 boxes do not describe today's deployed components.

The live lab contains two spines, three leaves and seven endpoints. Both spines connect to every leaf. C3 controls A1's attachment inside L1; B1 and BMS keep their existing tenant paths.

```mermaid
flowchart TB
    S1[Spine S1] --- L1[Leaf L1]
    S1 --- L2[Leaf L2]
    S1 --- L3[Leaf L3]
    S2[Spine S2] --- L1
    S2 --- L2
    S2 --- L3
    L1 --- C3[C3 policy stage inside L1]
    C3 --- A1
    L1 --- B1
    L1 --- Sensor
    L2 --- A2
    L2 --- B2
    L3 --- CCTV
    L3 --- Door
```

## Open the network from Windows

Open PowerShell and run:

```powershell
cd C:\wic2005-teras-hub
.\scripts\open-c3.ps1
```

The launcher uses the already configured VM, pinned SSH key, loaded `teras-c3:dev` image and `/home/c3/lab/project-manual` source copy. It starts the VM if needed, retaining the memory guard. If SSH is not ready just after boot, wait about a minute and rerun. Docker Desktop can stay closed. No extra download is required on this prepared PC.

Startup may take a minute. Expect IPv4 and IPv6 `PASS` lines, then a `mininet>` prompt. These startup checks verify 8080 access, 8081 denial with increasing policy drop counters, a working A2 8081 listener, and working B-tenant services. The console leaves the services running for your manual commands. This setup is a development lab; C4 managed changes and live C5 repair are not active.

## Explore and test at the Mininet prompt

### Enter commands one at a time

Wait until a fresh `mininet>` prompt appears before entering the next command. Copy only one command line at a time, without the prompt prefix. Mininet can forward terminal input to a running node command: pasting several lines together may feed later commands into that node's shell instead of the Mininet console.

Symptoms include mixed output or errors such as `bash: lip: command not found`, `bash: 1ping: command not found`, or `bash: sensor: command not found`. These messages indicate that the shell received an unexpected command; they do not by themselves show a network fault. At an idle `mininet>` prompt, press **Ctrl+U** to clear unfinished input and re-enter one command. If a command is still running, let it finish or press **Ctrl+C**, then wait for the prompt. Retry the affected check before judging its network result; a successful rerun does not require restarting the lab.

Commands containing `sh` below run inside the Linux container from Mininet. Commands beginning with a node name run in that node's namespace. PowerShell commands such as `.\scripts\open-c3.ps1` belong at the Windows `PS C:\wic2005-teras-hub>` prompt, after leaving Mininet with `exit`.

### C1 intent validation

The first `sh` below is a Mininet command that runs a shell in the lab container. These commands read the VM's source snapshot, not subsequent edits in Windows:

```text
sh python3 automation/validate.py intent/teras-hub.yaml
sh python3 automation/validate.py intent/examples/bad-tenant-in-management.yaml
sh bash tests/run_c1_tests.sh
```

Expect the baseline to be valid with a fingerprint; the deliberately invalid example must be rejected. The example suite must finish with `All C1 tests behaved as expected.` A rejection is the expected result for bad examples. This checks C1 validation, not future C4 rejection/rollback behavior on deployed devices.

An `ok` line beside a `bad-*.yaml` file means the validator correctly rejected that example. `WRONG` indicates an unexpected result. The baseline fingerprint for the current checked snapshot is `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3`; an intentional semantic intent change can legitimately change that fingerprint.

### C2 topology and C3 policy

Type commands one at a time, without copying the `mininet>` prefix:

```text
nodes
net
dump
policy
c3check
```

`nodes` lists all nodes; `net` lists connections; `dump` shows interfaces and PIDs. `policy` displays this backend's live rules and counters using its private OVS socket or nftables namespace. `c3check` repeats the startup service checks.

For this topology, `nodes` should list `a1 a2 b1 b2 cctv door l1 l2 l3 s1 s2 sensor`: five fabric devices and seven endpoints. In the healthy baseline, L1's route to `10.3.0.102/32` should show equal-weight paths via `10.3.0.2 dev eth1` and `10.3.0.6 dev eth2`, either directly or through the route's referenced next-hop group. Group IDs can vary. Successful IPv4/IPv6 A1-to-A2 and Sensor-to-CCTV pings demonstrate those tested same-tenant paths; they do not alone establish cross-tenant isolation or equal traffic distribution.

| Command | Expected result |
|---|---|
| `a1 ping -c 2 10.3.1.20` | IPv4 replies from A2 |
| `a1 ping -6 -c 2 fd00:4903:1::20` | IPv6 replies from A2 |
| `a1 curl --noproxy '*' --max-time 3 -fsS http://10.3.1.20:8080/` | Body `a2` |
| `a1 curl --noproxy '*' --max-time 3 -fsS http://10.3.1.20:8081/` | Timeout/failure; no `a2` body |
| `a2 curl --noproxy '*' --max-time 3 -fsS http://10.3.1.20:8081/` | Body `a2`; blocked test has a live receiver |
| `a1 curl --noproxy '*' --max-time 3 -g -fsS 'http://[fd00:4903:1::20]:8080/'` | Body `a2` over IPv6 |
| `a1 curl --noproxy '*' --max-time 3 -g -fsS 'http://[fd00:4903:1::20]:8081/'` | Timeout/failure over IPv6 |
| `b1 curl --noproxy '*' --max-time 3 -fsS http://10.3.1.20:8081/` | Body `b2`; C3 is scoped to A1 |
| `sensor ping -c 2 10.3.2.20` | Replies from CCTV within BMS |
| `l1 ip route show 10.3.0.102/32` | Route to L2; inspect its next-hop group below |
| `l1 ip nexthop show` | Group containing paths through both spines |
| `l1 ip -d link show vx100` | VXLAN VNI 100, remote L2 endpoint 10.3.0.102 |

Run `policy` again after the blocked request to inspect counters. A/B intentionally share IP addresses; response bodies `a2` and `b2` identify the tenant. The Windows browser cannot directly reach these namespace-only addresses. Tests must originate from the named nodes in this console.

For an optional C2 single-link outage check, run `s1 ip link set eth1 down`, allow OSPF to converge, then inspect `l1 ip route show 10.3.0.102/32` and `l1 ip nexthop show`. The route should use the surviving S2 path; `a1 ping -c 2 10.3.1.20` and `c3check` should still pass. Restore with `s1 ip link set eth1 up`, allow up to 60 seconds, and confirm both paths return. Inspect the group referenced by that route's `nhid`; unused next-hop objects may also appear. Restore this link before any other fault or change of backend.

### Record your manual result

| Component | Mark passed when | Scope |
|---|---|---|
| C1 | Baseline is valid, the invalid example is rejected, and the example/fingerprint suite finishes successfully | Intent and schema validation |
| C2 | Expected nodes/links and both baseline spine paths appear; the listed same-tenant IPv4/IPv6 and BMS probes succeed | Inspected topology, routing and connectivity; optional outage recovery if performed |
| C3 OpenFlow | `c3check` passes both families; allowed requests return `a2`, denied requests fail with a live receiver and increasing policy drop counters; B's service returns `b2` | Manual service/policy checks on OpenFlow |
| C3 nftables | The same checks pass after closing OpenFlow and opening a fresh nftables session | Manual service/policy checks on nftables |

Keep terminal output with the backend, source snapshot and date, and record any failed checks or retries. The startup message `Error setting resource limits. Mininet's performance may be affected.` is a lab resource warning; evaluate the actual test results and avoid using an active manual session for comparative performance claims. A timeout on A1's blocked port 8081 is expected; a timeout on its allowed port 8080 is a failure to investigate.

This checklist is a manual demonstration, not the entire acceptance suite. The archived acceptance run also checks packet markers, isolation, spoofing, fragments, faults and repeated measurements. C4's change service and live C4/C5/C6 integration are separate outstanding work; C5 monitoring/simulated recovery and C6's validation-only management service already exist.

## Switch method and close

Type `exit` to close the current network and stop its services and daemons. Then, back in PowerShell:

```powershell
.\scripts\open-c3.ps1 -Backend nftables
```

Repeat the same commands. `policy` now shows the bridge-family nftables rules and counters. Each invocation creates a fresh lab; it does not hot-swap a running network. Run one manual lab at a time and avoid manual sessions during benchmark measurements.

Session state and daemon logs are saved inside Ubuntu under `/home/c3/lab/manual-evidence/session-<timestamp>`. The launcher uses a VM source snapshot prepared for this review; later code edits in Windows require updating that VM copy.

The five-round acceptance result is in [run 04](../../evidence/c3/run-04/README.md). To verify that saved evidence without starting a network, run from the Windows repository:

```powershell
python -B -m comparison.evidence evidence/c3/run-04/c3
python -B tests/check_c2_evidence.py evidence/c3/run-04/c2
```

## Final review and console verification

The final review revalidated the saved 10-trial/2,684-case C3 archive and the 812-check/seven-phase/67-PCAP C2 archive. `git diff --check` passed. Shared ADR files, intent/schema, monitoring, recovery and security implementations have no edits.

The new console setup was separately started with `--check-only` for both OpenFlow and nftables; both passed IPv4/IPv6 service identity, deny-counter and unaffected B-tenant checks. The actual Windows launcher was then tested through pinned SSH with an interactive TTY: `nodes` and `net` showed all 12 nodes, `c3check` passed, A1 received `a2` on port 8080, A1 timed out on 8081, B1 received `b2` on 8081, and `policy` displayed live OpenFlow counters and the explicit default drop. `exit` closed that test session. The interactive helper is separate from the validated comparison runner; the paired benchmark was not rerun for this console-only addition.
