---
title: "Host Provider"
description: "Configure machines that already exist and that no provider creates, with Ansible playbooks and Tailscale enrollment"
audience:
  - users
tags:
  - providers
---

# Host Provider

The host provider configures a machine that already exists. A typical case is a VPS on a long-term contract whose host offers no management API. InfraFoundry never creates, rebuilds or deletes the machine: it records the host in the state database, runs Ansible against it on `infra apply`, and only forgets it on `infra destroy`.

## Supported Resources

| Type | Description |
|------|-------------|
| `host` | An existing machine reachable over SSH, or the controller itself |

## Configuration

Host resources go in `envs/<env>/host/host.yaml` under a top-level `host:` key, and the provider is listed in the environment's `settings.yaml`:

```yaml
# envs/prod/settings.yaml
name: prod
providers:
  - host
```

```yaml
# envs/prod/host/host.yaml
host:
  - name: vps-01
    address: vps-01.example.com      # or 192.0.2.10 / 2001:db8::10
    ssh_user: admin
    ssh_port: 22
    ssh_private_key_file: ~/.ssh/id_example
    groups: [webservers]
    ansible:
      playbooks:
        - playbooks/base.yml
      vars:
        db_password: outputs.storage.db_password   # another provider's Terraform output
        backup_token: secret://sops/backup.token
        backup_bucket: example-backup               # a plain value
    routes:
      - destination: 192.0.2.0/24
        gateway: 198.51.100.1
        interface: eth0              # optional; found from the gateway when omitted
    tailscale:
      auth:
        oauth:
          client_id_secret: tailscale.oauth_client_id
          client_secret_secret: tailscale.oauth_client_secret
      advertise_tags: [tag:example]
```

`client_id_secret`, `client_secret_secret` and `auth_key_secret` take a dotted secret path or a `secret://sops/...` or `secret://bitwarden/...` URI. See [Bitwarden / Vaultwarden secret backend](../configuration/secrets-vaultwarden.md).

| Field | Meaning |
| :--- | :--- |
| `name` | Host name; the inventory host and the resource name. |
| `connection` | `ssh` (default) or `local`; see [Local Connection](#local-connection). |
| `address` | Required unless `connection: local`. An IPv4 or IPv6 address or a DNS name. It must not start with `-`. |
| `ssh_user` | SSH only. Login user. Defaults to Ansible's default (the current user). |
| `ssh_port` | SSH only. SSH port, 1 to 65535. Default 22. |
| `ssh_private_key_file` | SSH only. Private key path passed to SSH and Ansible. |
| `groups` | Ansible inventory groups. Names match `[A-Za-z_][A-Za-z0-9_]*`. |
| `ansible.playbooks` | Playbooks run against the host, in order. Paths are relative to the config repo and must stay inside it. |
| `ansible.vars` | Variables handed to the host's own playbooks: a name mapped to an `outputs.<provider>.<output>` reference, a `secret://` URI or a plain scalar. See [Variables From Other Providers](#variables-from-other-providers). |
| `routes` | Static routes written as systemd-networkd drop-ins; see [Static Routes](#static-routes). |
| `tailscale` | Enrollment block; see below. |

The SSH-only fields are an error with `connection: local`. Unknown keys are reported as warnings.

## Local Connection

`connection: local` makes the host the machine InfraFoundry runs on, for example to manage its own static routes. The inventory entry is only `ansible_connection: local`, so the built-in playbooks and your own run on the controller without SSH. `address` and the SSH-only fields are rejected.

```yaml
host:
  - name: controller1
    connection: local
    routes:
      - destination: 192.0.2.0/24
        gateway: 198.51.100.1
```

- `become: true` in the built-in playbooks becomes local `sudo`. The runner is non-interactive, so the user running foundry needs passwordless sudo.
- Ansible picks the controller's system Python, not the virtualenv's. A playbook that needs libraries from the virtualenv can set `ansible_python_interpreter` through `ansible.vars`.
- Normally only one host in an environment is local.

## What Apply Does

`foundry infra apply --env prod` writes `generated/prod/ansible/host/` (`inventory.yml`, `ansible.cfg`, `routes.yml` when a host has a `routes:` key and `tailscale.yml` when a host has a `tailscale:` block) and then runs, for each host, `ansible-playbook -i inventory.yml --limit <host> <playbook>`: the routes playbook first, then the enrollment playbook, then the host's own playbooks. The Ansible `roles_path` is the config repo's `roles/` directory. The generated `ansible.cfg` sets `host_key_checking = True`, so each host's key must be in your `~/.ssh/known_hosts` (see [SSH Host Key Checking](../guides/ssh-host-key-checking.md)). `host_key_checking` and `known_hosts` apply to SSH hosts only.

The host is a tracked resource. It appears in `infra deployed`, and `-r vps-01` and `-P host` scope a run to it. The first apply records a `create`, later ones an `update`, so `on_create` and `on_update` handlers fire. The generated Terraform is an empty `terraform {}` block, since nothing is managed through Terraform.

The playbooks themselves must be idempotent: they run on every apply.

## Variables From Other Providers

`ansible.vars` maps an Ansible variable name (`[A-Za-z_][A-Za-z0-9_]*`) to one of:

- `outputs.<provider>.<output>`: the string value of another provider's Terraform output, read with `terraform output -json` (or `tofu`, per the environment's `iac_tool`) in that provider's directory, as for the [Kubernetes provider](kubernetes.md#secrets). The producer is always applied first, whatever `provider_order` says (see [Dependency Ordering](../configuration/dependency-ordering.md)), and a host cannot name its own outputs.
- a `secret://` URI, resolved through the environment's secret backends.
- any other scalar (string, number, boolean), passed through unchanged.

At apply, the values are written to a mode 0600 JSON file in a temporary directory and the host's own playbooks run as `ansible-playbook -i inventory.yml --limit <host> -e @<file> <playbook>`. Only the path is on the command line. The file is deleted when that host's runs finish, also on failure, and the values never reach `generated/`, the config repo, the logs or an error message. The built-in playbooks (routes, Tailscale enrollment) do not receive the file. An output that cannot be read fails the host before any playbook runs, with the reference named.

`infra plan` reads the outputs leniently: an output not yet applied gets a placeholder and a warning, and no playbook runs.

Tasks that use these variables should set `no_log: true`, since Ansible prints task arguments otherwise.

## Static Routes

`routes:` is a list of routes the host should have. Each item has:

- `destination`: a CIDR network with no host bits set (`192.0.2.0/24`, `2001:db8::/32`). Required, and unique within the host.
- `gateway`: an IP address of the same family as the destination. Required.
- `interface`: the interface name (at most 15 characters, not starting with `-`). Optional; when omitted, the host is asked which interface reaches the gateway (`ip -j route get`). Required for an IPv6 link-local gateway.

An unknown key in a route is a warning.

For a host with a `routes` key, apply runs a built-in playbook, `routes.yml`, before anything else, with `become`. It needs systemd-networkd to manage the interface, which includes netplan on the networkd renderer, and a networkd recent enough for `networkctl status --json`. NetworkManager is not supported: an interface without a network file fails with a clear message.

The playbook asks networkd which `.network` file manages the interface and writes `/etc/systemd/network/<network file>.d/90-infrafoundry-routes.conf` beside it, with one `[Route]` section per route. A drop-in applies to every interface its `.network` file matches. The first line of the file is the marker `# Managed by InfraFoundry; overwritten on apply.`. `networkctl reload` runs only when a drop-in was written or removed, and the playbook then checks that each route is installed. A second apply with the same routes changes nothing.

- `routes: []` removes every route InfraFoundry wrote on the host. Dropping the `routes` key leaves them in place.
- Only files named `90-infrafoundry-routes.conf` that carry the marker are changed or removed, and routes InfraFoundry removed from a file are also deleted from the running table. Hand-written drop-ins and routes are never touched, and drop-in directories are never removed.
- If a hand-written drop-in already declares the same route, networkd sees a duplicate. Delete the hand-written one after the first apply.
- To configure the machine InfraFoundry runs on, see [Local Connection](#local-connection).

## Tailscale

The `tailscale:` block is the one the [cloud instances take](tailscale.md#instance-tailscale-block) and is validated the same way. Differences:

- Enrollment runs at apply through a built-in playbook. It installs Tailscale when missing, skips a host that is already `Running`, and otherwise runs `tailscale up` with the settings of the block.
- `additional_parts` is cloud-init only and is an error here.
- `advertise_exit_node` is cloud-init only and is an error here.
- The auth secret is passed to that run in the `INFRAFOUNDRY_TAILSCALE_AUTH_KEY` environment variable. The playbook writes it to a mode 0600 temporary file on the host, passes it as `--auth-key=file:<path>`, and removes the file afterwards. It is never written to the inventory or to the controller's disk, and tasks that handle it use `no_log`.
- On `infra destroy`, [tailnet device removal](tailscale.md#removing-the-tailnet-device-on-destroy-or-replace) applies to the host like any other resource.

## Install Target for Certificates

A host can receive a Let's Encrypt certificate issued by the [ACME provider](acme.md): a `certificate` resource names it as its `target`. The host provider implements the optional install hook, so nothing needs configuring on the host resource beyond `address`, `ssh_user`, `ssh_port` and `ssh_private_key_file`, which the install reuses.

A host with `connection: local` cannot be a target: the install needs SSH.

The install is non-interactive and strict: SSH runs with `BatchMode=yes` and `StrictHostKeyChecking=yes`, so the host's key must be in your `~/.ssh/known_hosts` (see [SSH Host Key Checking](../guides/ssh-host-key-checking.md)). The certificate and key travel on standard input, never on a command line. Each file is written to `<path>.infrafoundry-new` under `umask 077`, given its owner and mode, and then one remote command backs up the old files, moves the new ones into place and runs the `reload` argv. If a move or the reload fails, the old files are restored, the reload runs again and the install reports the failure; the temporary files are removed either way. With `sudo: true` the remote commands run through `sudo -n`, which needs a passwordless rule on the host. Afterwards `foundry certs` connects to the `verify` port and compares the SHA-256 of the served certificate with the installed one.

## Destroy

`foundry infra destroy --env prod -r vps-01` marks the host `DELETED` in the state database, fires its `on_destroy` handlers and removes its tailnet device. It never contacts the machine, and the machine, Tailscale on it and anything the playbooks installed stay as they are.

Removing a host from the YAML does not forget it. Run `infra destroy -r <host>` first.

## Doctor

`foundry infra doctor --env prod -P host` checks the schema (including `ansible.vars` names, values and `outputs.*` syntax; it does not read the outputs), the `tailscale:` secret references, that `ansible-playbook` is installed (a warning when not), and that each host accepts an SSH login (`ssh -o BatchMode=yes -o ConnectTimeout=10 ... true`). The key must work without a prompt. The SSH probe is skipped for a host with `connection: local`.

## Not Covered

- Drift detection: InfraFoundry does not compare the machine with its configuration.
- Creating or rebuilding the machine.

## Related

- [ADR-0022](../decisions/0022-existing-hosts-are-configured-through-a-host-provider-and-runner-that-never-create-or-delete-the-machine.md)
- [Tailscale Provider](tailscale.md)
