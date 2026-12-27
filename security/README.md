# C6 security

C6 implements the host-only management boundary in [ADR-006](../docs/adr/ADR-006.md). The C6 service supports intent validation through C1. The separate [C4 change API](../automation/PHASE_2A.md) uses the same bearer validation and defines its own operator and recovery permissions.

## Request flow

1. The CLI requires a valid `TERAS_HUB_MANAGEMENT_TOKEN` and an available C1 `yanglint` executable before opening a listener. Use `127.0.0.1` for IPv4 or `::1` for IPv6. Each service instance opens one address. The IPv6 socket is IPv6-only. The token is removed from the service's process environment before starting C1 work.
2. Every management request requires one `Authorization: Bearer` header, including requests made locally or through an SSH tunnel. The handler compares token digests with `hmac.compare_digest`. Query parameters do not authenticate requests.
3. `POST /management` accepts a small JSON object with `device`, `operation` and, for validation, `intent`. The explicit device IDs are `s1`, `s2`, `l1`, `l2`, and `l3`, from the current intent. Device selection checks scope. C1 still validates the whole intent.
4. The operation allowlist contains only `validate_intent`. The intent ID `baseline` maps to `intent/teras-hub.yaml`. The ID `invalid-example` maps to the existing `intent/examples/bad-tenant-in-management.yaml` fixture. Clients select an ID. The adapter rejects symlink escapes and snapshots the approved file in a private temporary directory before invoking the existing C1 validator. The request supplies no command, executable, raw file path, or helper arguments.
5. A valid result returns HTTP 200 and the C1 fingerprint. Invalid intent returns 422. Missing or wrong credentials get 401, out-of-scope devices or operations get 403, and malformed requests get 400. The reserved C6 operation names `read`, `plan`, `apply` and `verify` return 501. Unavailable approved files, audit storage, or validator execution return 503 with a fixed error code.

The [service](service.py) owns HTTP, authentication and allowlists. The [C1 validation adapter](validation.py) owns the read-only catalog and validation call. This validation service has no write path. The separate C4 API owns authenticated operator changes and the restricted C5 recovery contract. C4 validates the approved intent and binds it to the plan, apply and verify sequence. [Final integration evidence](../evidence/integration/phase5-run-01/acceptance.md)

## Start and test locally

Use Python 3.12 or later and a trusted `yanglint` on the service user's PATH. The course C1 environment can be used if it has that Python version and the C1 tools. Install the existing C1 Python dependency in your environment.

```sh
python -m pip install -r security/requirements.txt
```

Generate a new token with `secrets.token_urlsafe(32)` and store it in your approved secret storage. The service accepts 32–128 URL-safe ASCII characters. [The example environment file](.env.example) shows the variable name and a placeholder. The application reads the process environment and does not load dotenv files. Git already ignores real `.env` and `.env.*` files.

For an interactive Bash session, paste the token into a hidden prompt.

```bash
read -r -s -p 'Management token: ' TERAS_HUB_MANAGEMENT_TOKEN
printf '\n'
export TERAS_HUB_MANAGEMENT_TOKEN
python -m security --bind 127.0.0.1 --port 8766
unset TERAS_HUB_MANAGEMENT_TOKEN
```

Use `--bind ::1` to run on IPv6 loopback. Stop the process with Ctrl+C. The default audit file is `.cache/c6/audit.jsonl`. Use `--audit-log PATH` to choose a file in a directory controlled by the service user.

In a separate terminal, check an unauthenticated request. Expect HTTP 401.

```sh
curl -i -H 'Content-Type: application/json' -d '{"device":"l1","operation":"validate_intent","intent":"baseline"}' http://127.0.0.1:8766/management
```

For an authenticated request, prompt without putting the token in the command line or URL. Expect HTTP 200.

```sh
python -c 'import getpass,http.client,json; c=http.client.HTTPConnection("127.0.0.1",8766,timeout=5); c.request("POST","/management",json.dumps({"device":"l1","operation":"validate_intent","intent":"baseline"}),{"Content-Type":"application/json","Authorization":"Bearer "+getpass.getpass()}); r=c.getresponse(); print(r.status,r.read().decode()); c.close()'
```

Change the intent ID in that command to `invalid-example` to check HTTP 422. Run the automated suite from the repository root.

```sh
python -m unittest discover -s security/tests -v
```

The tests use disposable generated tokens, temporary files and local loopback sockets. The real C1 HTTP case skips where `yanglint` is unavailable. The symlink case skips on hosts that disallow test symlink creation. IPv6 tests skip only when the host cannot bind IPv6 loopback. See the [C6 evidence guide](../evidence/c6/README.md) for the executed checks.

## Remote access through SSH

Keep the service on the management host's loopback. Verify the SSH server host key through a trusted channel. From the administration workstation, open a local forward bound to the workstation's IPv4 loopback.

```sh
ssh -N -T -o ExitOnForwardFailure=yes -o StrictHostKeyChecking=yes -L 127.0.0.1:18766:127.0.0.1:8766 admin@MANAGEMENT_HOST
```

Replace `admin@MANAGEMENT_HOST` with the approved SSH account and host. Run the same authenticated HTTP check against workstation port 18766. If the host service uses IPv6 loopback, use `[::1]:8766` as the forwarding destination. SSH authenticates access to the host. The forwarded HTTP request still requires the C6 bearer token. Store SSH private keys outside the repository. [OpenSSH local forwarding](https://man.openbsd.org/ssh.1)

On the management host, check `ss -ltn 'sport = :8766'` on Linux or `Get-NetTCPConnection -State Listen -LocalPort 8766` on Windows. Confirm only the selected loopback address appears. Check the forwarded port on the workstation the same way and close the tunnel after use. SSH setup and tunnel delivery remain deployment checks.

## Audit and threats

The local audit log records UTC timestamps and fixed event names for startup and shutdown, authentication, requests rejected by the allowlists, validation and unavailable C4 work. It excludes HTTP request text, headers, request bodies, C1 diagnostics and raw exceptions. Log storage depends on host permissions and available disk. It provides no tamper protection or centralized retention. Incoming operations fail closed if the service cannot record their audit events.

| Threat | Impact | Implemented control | Tested evidence | Residual risk |
|---|---|---|---|---|
| Missing or stolen token | High, unauthorized management | Required bearer header, generated token and constant-time comparison | Missing, incorrect, duplicate, query-only and valid authentication tests | A stolen valid token can be reused wherever the listener is reachable. Rotate by restarting with a new token. |
| Unauthorized device | High, access outside approved scope | Fixed allowlist from declared device IDs | Unknown device refusal and allowlist-to-intent comparison | C4 also limits writes to resources declared in the validated intent. |
| Unauthorized operation | High, unapproved changes | Validation-only dispatch on C6. Separate operator and C5 roles on C4 | Unknown operation and role or origin refusal without managed writes | Rotate compromised credentials and keep management loopback-only. |
| Arbitrary command execution | High, host compromise | Exact request fields, immutable intent catalog and fixed C1 adapter | Command and executable fields refused. Real integration observes only the existing fixed C1 helper. | Python, the C1 toolchain and the checkout are trusted. |
| Tenant access to management | High, unauthorized administration | Explicit loopback listeners, with SSH forwarding documented for remote use | IPv4 and IPv6 listener tests, wildcard refusal and Phase 5 tenant-loopback refusals | Remote SSH access is documented; the lab itself uses loopback-only management. |
| Invalid intent | High, misconfiguration | Existing C1 schema and semantic checks through a private snapshot | Real baseline acceptance and invalid fixture rejection, path and symlink rejection | C4 binds every plan and apply to the exact validated intent fingerprint. |
| Secret leakage | High, credential compromise | Environment token, fixed replies and structured event-only audit | Dummy token and raw exception redaction, placeholder check | Protect shell sessions, secret storage and the trusted host. |
| Fake VXLAN traffic and tenant-to-BMS access | High, isolation bypass or building-system access | C2 port and VNI isolation plus the A1 policy stage | Archived topology and packet coverage, plus scoped Phase 5 identity and BMS route checks | A1 filtering and scoped recovery controls cover specific paths. |

This lab service assumes a trusted host, checkout and executable search path. Full host compromise is outside its protection boundary. VXLAN provides segmentation without encryption. Loopback and SSH forwarding do not create a separate management network. The service uses Python's [lab-suitable HTTP server](https://docs.python.org/3.12/library/http.server.html) and a static bearer credential. A slow local client or validator can delay other requests. [Verification scope and evidence](../docs/EVIDENCE_INDEX.md)
