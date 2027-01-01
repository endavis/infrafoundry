# AssignSettingsController.php — Provenance & Maintenance

## Upstream lineage

Forked from szymczag's gist `df152a82e86aff67b984ed3786b027ba`
(<https://gist.github.com/szymczag/df152a82e86aff67b984ed3786b027ba>),
under BSD-2-Clause. The base gist provides `addItem` (auto-numbered
OPT name) and `delItem` only. This file is a maintained fork with
explicit additions enumerated below.

## License

BSD-2-Clause (inherited from the upstream gist). The fork copyright
is dual: original by Maciej Szymczak (2025); fork modifications by
the InfraFoundry contributors (2026).

## Modifications relative to upstream gist

| Addition                            | Surface                              | Rationale                                                                            |
| :---------------------------------- | :----------------------------------- | :----------------------------------------------------------------------------------- |
| `setItemAction($identifier)`        | In-place update by logical name      | Production CRUD requires update-without-delete-and-recreate.                         |
| `getItemAction($identifier)`        | Single-item fetch                    | Verification + introspection in `inspect`/`migrate` flows.                           |
| `searchItemAction()`                | Controller-side list                 | Confirms the extended controller is installed and reachable.                         |
| Explicit `name` field on `addItem`  | Bind a specific `optN` on creation   | Cutover continuity — keeps logical names stable between the legacy and the new box.  |
| IPv6 support across add/set         | `ipv6Type`, `ipv6Address`, `ipv6Subnet`, `ipv6Track` | Production write path needs dual-stack (no upstream IPv6).            |
| `setItem` accepts `lan`/`wan`; relink apply on a device change | `setItemAction` | The device of `lan` and `wan` must be changeable; `delItem` still refuses them. A device change writes OPNsense's pending-changes file and runs `interface apply` so the old device is cleared (#2147). The same apply runs when the mode of the IPv4 or IPv6 stack changes, so the old DHCP client is stopped before the static address is set (#2154). Firmware without the class gets a `warning` in the reply. |
| In-place `setItem` + `keep` stack type | `setItemAction`, `ipv4Type`/`ipv6Type` = `keep` | An update must not destroy config it does not model (gateway, mtu, dhcp client options, track6 prefix id); `keep` leaves an unmanaged address stack alone (#1902). |
| `setAddressAction($identifier)`     | Change only `ipaddr`/`subnet` or only `ipaddrv6`/`subnetv6`, any interface, optional detached reconfigure | Management-address cutover: an address-only change that writes nothing else (#1903, #1908). |
| Removed legacy `sessionClose()` x2  | Two call sites                       | Modern OPNsense rejects the call (Paradoxis comment 2026-02-25 on the gist).         |
| DHCPv6 stored as `dhcp6`            | `ipaddrv6` in add/set, `stackModeChanged`, get/search reader | The payload type stays `dhcp`; `config.xml` names DHCPv6 `dhcp6`. The reader also accepts the `dhcp` earlier versions wrote. Write and read of `dhcp6` verified on a test firewall; the old `dhcp` value was not (#2148). |

LoC delta vs. upstream: ~265 net-new (additions + minor refactor for shared
validation helpers).

## Maintenance ownership

InfraFoundry now owns this code. Upstream gist updates are not
auto-merged. PR-back of the IPv6/setItem extensions to the original
gist is tracked as a follow-up. If upstream issues a security fix,
the responsibility for forward-porting is the InfraFoundry
maintainer's, per ADR-0014's risk register.

## Deployment path on OPNsense

`/usr/local/opnsense/mvc/app/controllers/OPNsense/Interfaces/Api/AssignSettingsController.php`

The MVC autoloader discovers the file at this path; the URL routing
maps `AssignSettingsController` to `assign_settings`, so REST calls
go through `/api/interfaces/assign_settings/<action>`.

### SSH target resolution

The one-time install SCPs the file over SSH. `InterfaceAssignmentManager`
resolves the target from `provider_settings.opnsense` in the env's
`settings.yaml` (#1274):

| Field | Precedence |
| :--- | :--- |
| host | `OPNSENSE_SSH_HOST` (only with `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE=1`), then `ssh_host`, then the hostname of the resolved `api_url` |
| user | `OPNSENSE_SSH_USER`, then `ssh_user`, then `root` |
| port | `OPNSENSE_SSH_PORT`, then `ssh_port`, then `22` |
| key | `OPNSENSE_SSH_KEY`, then `ssh_key`, then none (ssh-agent / `~/.ssh/config`) |

Set `ssh_host` when sshd is not on the `api_url` host, for example a box
whose API listens on the WAN (443) while SSH is only open on the LAN. The
host follows the same gate as the API credentials, so a stray
`OPNSENSE_SSH_HOST` or `OPNSENSE_API_URL` export cannot redirect the install;
a differing, ignored `OPNSENSE_SSH_HOST` logs one WARNING. User, port and key
cannot pick a different box and are always read. Authentication is by key
only (agent, `ssh_key` or `~/.ssh/config`); there is no password support.
`provider_ssh.opnsense` (the terraform SSH tfvars) is not read by the installer.

## Authn / authz inheritance

Extends `OPNsense\Base\ApiControllerBase`, which inherits OPNsense's
standard authentication + CSRF protection. API key + secret HMAC are
honored via the existing dispatcher; no auth code lives in this
file.

## Security review summary (Gate (3) for #720)

Performed against this fork. See PR description for the rendered
write-up.

- **Input validation:** All payload fields read via
  `$this->request->getPost()` or `$this->getModel()->Item->fromArray()`.
  Each `<field>Type` value is checked against a closed set of constants
  before any state is touched. `name` (when supplied via the explicit-name
  extension) is validated against `^opt\d+$` and uniqueness within the
  current `<interfaces>` block.
- **Authn / authz:** Inherits `ApiControllerBase`. OPNsense's API
  key + CSRF surface applies unmodified; no privilege-bypass code
  is added in the fork.
- **File-system access:** `Config::save()` (XML config persistence)
  only. No direct I/O, no `exec`, no `shell_exec`, no `system`, no
  `popen`, no `passthru`. The reconfigure side effect goes through
  `Backend::configdRun('interface reconfigure all')` which is the
  documented OPNsense IPC path; the command is a constant string,
  not built from user input.
- **setAddress (#1903, #1908):** writes only `ipaddr` and `subnet` on a node whose
  current address is static IPv4, or only `ipaddrv6` and `subnetv6` on a node whose
  current address is static IPv6 (one family per call), and validates input with the
  same `validateIpv4`/`validateIpv6` as `setItem`. The only new argument to `configdRun` is a
  boolean `detach` parsed with `FILTER_VALIDATE_BOOLEAN`; the command string
  stays constant. No new shell or filesystem surface.
- **setItem on lan/wan (#2147):** the `lan`/`wan` refusal is removed from `setItem`; the
  uuid format check, the exists check, the per-field validation and the device collision
  check still apply. `delItem` keeps its refusal. A device change adds one filesystem
  surface: OPNsense's own pending-changes file (`NetworkInterface::getTodoFilename()`),
  written through `FileObject` and removed on every path. Two more configd commands
  (`interface apply`, `filter reload skip_alias`) are constant strings.
- **Mode change relink (#2154):** `setItem` also uses the relink apply when the mode of the
  IPv4 or IPv6 stack changes. The mode is read from the live node before it is changed, and
  the pending-changes refusal comes first. No new input, command or file surface. On firmware
  without `NetworkInterface` the reply adds a fixed `warning` string.
- **Privilege escalation surface:** None added. The configd call
  inherits the existing OPNsense privilege model; the action runs
  under the same uid/gid as every other GUI-driven interface
  reconfigure.
- **Injection surface:** No SQL (OPNsense uses XML config). The
  XPath expressions used to write into `<interfaces>` are
  parameterized by static keys; user input only flows into
  attribute *values*, never into XPath structure.

Findings list: none introduced by this fork beyond the upstream
gist's own surface. The fork's net-new LoC reuses existing
OPNsense base-class validation helpers.

## Issue references

- Spike + extension: PR [#716](https://github.com/endavis/infrafoundry/pull/716) (issue #715)
- ADR-0014 amendment recording the mechanism: PR [#718](https://github.com/endavis/infrafoundry/pull/718) (issue #717)
- Production conversion (this lift): #720
- SSH target read from `provider_settings.opnsense`: #1274

## Re-running the security review

If upstream changes (or a future fork merges new sources in), a
reviewer should:

1. Diff `AssignSettingsController.php` against the previous tagged
   version inside this directory.
2. Re-walk the bullets in the security review summary above.
3. Update this file's "Modifications relative to upstream gist"
   table.
4. Bump the security review date in the PR that lands the change.
