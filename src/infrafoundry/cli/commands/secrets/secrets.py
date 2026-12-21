"""Manage encrypted secrets commands."""

import os
import subprocess  # nosec B404  # runs age-keygen and sops with fixed argv
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import click

from infrafoundry.core import ssh_host_key_store as host_key_store
from infrafoundry.core.certs.store import SecretsWriter
from infrafoundry.core.config_edit import ConfigEditError
from infrafoundry.core.exceptions import InfraFoundryError, SecretError
from infrafoundry.core.generated_secrets import (
    GeneratedSecretStore,
    build_generated_store,
    uses_secret_backend,
)
from infrafoundry.core.jumphost_preflight import deployment_state
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_instances import declared_instances, instance_provider_id
from infrafoundry.core.secrets import SecretManager
from infrafoundry.core.secrets.age_key_manager import create_sops_config

from ...decorators import with_orchestrator
from ...utils import console, raise_cli_error
from ..config_edit_common import build_backend_editor, build_editor, run_edit


@click.group()
def secrets() -> None:
    """Manage encrypted secrets."""
    pass


@secrets.command("init")
@click.option(
    "--key-file",
    default=None,
    help="Path to age key file (defaults to envs/age.key in config repo)",
)
@click.pass_context
def secrets_init(ctx: click.Context, key_file: str | None) -> None:
    """Initialize secrets with a new age key."""
    if key_file:
        key_path = Path(key_file)
    else:
        ctx_config_dir = ctx.obj.get("config_dir") if ctx and ctx.obj else None
        base_dir = Path(ctx_config_dir) if ctx_config_dir else None
        if not base_dir:
            config_repo = os.getenv("INFRAFOUNDRY_CONFIG_REPO")
            base_dir = Path(config_repo) if config_repo else Path.cwd()

        key_path = base_dir / "envs" / "age.key"

    if key_path.exists():
        console.warning(f"Key file already exists: {key_path}")
        return

    key_path.parent.mkdir(parents=True, exist_ok=True)

    # Generate age key using subprocess with hardcoded command (not user input)
    result = subprocess.run(  # fixed age-keygen/sops argv, no shell
        ["age-keygen", "-o", str(key_path)],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise click.ClickException(f"Failed to generate key: {result.stderr}")

    # Extract public key from output
    for line in result.stderr.split("\n"):
        if line.startswith("# public key:"):
            public_key = line.split(": ")[1]

            # Create .sops.yaml (call directly - SecretManager requires SOPS_AGE_KEY_FILE)
            create_sops_config(key_path.parent, public_key)

            console.success(f"Created age key: {key_path}")
            console.success(f"Created .sops.yaml with public key: {public_key}")
            console.info("Add to .env:")
            console.info(f"SOPS_AGE_KEY_FILE={key_path}")
            return

    raise click.ClickException("Failed to extract age public key from age-keygen output")


@secrets.command("encrypt")
@click.argument("file", type=click.Path())
def secrets_encrypt(file: str) -> None:
    """Encrypt a file with SOPS."""
    try:
        config_repo = os.getenv("INFRAFOUNDRY_CONFIG_REPO")
        if config_repo and not Path(file).is_absolute():
            file_path = Path(config_repo) / file
            config_dir = Path(config_repo)
        else:
            file_path = Path(file)
            config_dir = file_path.parent.parent if "secrets" in file_path.parts else Path.cwd()

        if not file_path.exists():
            raise click.ClickException(f"File not found: {file_path}")

        result = subprocess.run(  # fixed age-keygen/sops argv, no shell
            ["sops", "--encrypt", "--in-place", str(file_path)],
            capture_output=True,
            text=True,
            cwd=str(config_dir),
        )

        if result.returncode != 0:
            raise click.ClickException(f"Encryption failed: {result.stderr}")

        console.success(f"Encrypted: {file_path}")
    except click.ClickException:
        raise
    except SecretError as exc:
        raise_cli_error("Encryption failed", exc)
    except InfraFoundryError as exc:
        raise_cli_error("Encryption failed", exc)
    except Exception as exc:
        raise_cli_error("Encryption failed", exc)


@secrets.command("decrypt")
@click.argument("file", type=click.Path())
def secrets_decrypt(file: str) -> None:
    """Decrypt and display a SOPS-encrypted file."""
    try:
        config_repo = os.getenv("INFRAFOUNDRY_CONFIG_REPO")
        if config_repo and not Path(file).is_absolute():
            file_path = Path(config_repo) / file
        else:
            file_path = Path(file)

        if not file_path.exists():
            raise click.ClickException(f"File not found: {file_path}")

        result = subprocess.run(  # fixed age-keygen/sops argv, no shell
            ["sops", "--decrypt", str(file_path)],
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            raise click.ClickException(f"Decryption failed: {result.stderr}")

        # File content, byte for byte: no Rich markup parsing, wrapping or extra newline.
        click.echo(result.stdout, nl=False)
    except click.ClickException:
        raise
    except SecretError as exc:
        raise_cli_error("Decryption failed", exc)
    except InfraFoundryError as exc:
        raise_cli_error("Decryption failed", exc)
    except Exception as exc:
        raise_cli_error("Decryption failed", exc)


@secrets.command("rotate")
@click.option(
    "--env",
    "-e",
    required=True,
    help="Environment name (e.g., dev, prod)",
)
@click.option(
    "--new-key-file",
    type=click.Path(exists=True, path_type=Path),
    help="Path to new age key file (alternative to --generate-new-key)",
)
@click.option(
    "--generate-new-key",
    is_flag=True,
    help="Generate a new age key automatically",
)
@click.option(
    "--files",
    multiple=True,
    help=(
        "Specific file patterns to rotate (e.g., 'secrets.yaml'). Can be specified multiple times."
    ),
)
@click.option(
    "--no-verify",
    is_flag=True,
    help="Skip verification after re-encryption (not recommended)",
)
@click.option(
    "--no-backup",
    is_flag=True,
    help="Don't keep backup after successful rotation (not recommended)",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Show what would be rotated without actually rotating",
)
@click.pass_context
def secrets_rotate(
    ctx: click.Context,
    env: str,
    new_key_file: Path | None,
    generate_new_key: bool,
    files: tuple[str, ...],
    no_verify: bool,
    no_backup: bool,
    dry_run: bool,
) -> None:
    """Rotate secrets with a new age encryption key.

    Re-encrypts all secrets (or specific files) with a new age key. This is useful
    when rotating encryption keys for security compliance or after key compromise.

    The rotation process:
    1. Creates a backup of all encrypted files
    2. Generates a new age key (or uses provided key)
    3. Decrypts all secrets with the old key
    4. Updates .sops.yaml with the new public key
    5. Re-encrypts all secrets with the new key
    6. Verifies decryption works with new key
    7. Keeps backup (unless --no-backup specified)

    On failure, automatically rolls back to the backup.

    Examples:

        # Generate new key and rotate all secrets for dev environment
        infra secrets rotate --env dev --generate-new-key

        # Rotate with an existing new key file
        infra secrets rotate --env prod --new-key-file /path/to/new_age.key

        # Rotate specific files only
        infra secrets rotate --env dev --generate-new-key --files proxmox.yaml --files opnsense.yaml

        # Dry run to see what would be rotated
        infra secrets rotate --env dev --generate-new-key --dry-run

    IMPORTANT: After rotation, you must:
    1. Update SOPS_AGE_KEY_FILE to point to the new key
    2. Securely delete or archive the old key
    3. Distribute the new key to team members (if applicable)
    """
    try:
        if not generate_new_key and not new_key_file:
            raise click.ClickException("Must specify either --new-key-file or --generate-new-key")

        if generate_new_key and new_key_file:
            raise click.ClickException("Cannot specify both --new-key-file and --generate-new-key")

        # Get config directory
        config_dir = (ctx.obj or {}).get("config_dir")
        if not config_dir:
            config_repo = os.getenv("INFRAFOUNDRY_CONFIG_REPO")
            config_dir = Path(config_repo) if config_repo else Path.cwd()
        else:
            config_dir = Path(config_dir)

        secrets_dir = config_dir / "envs" / env

        if not secrets_dir.exists():
            raise click.ClickException(f"Environment directory not found: {secrets_dir}")

        console.print(f"\n[bold]Rotating secrets for environment: {env}[/bold]\n")
        console.print(f"[cyan]Secrets directory:[/cyan] {secrets_dir}")

        # Initialize secret manager
        secret_manager = SecretManager(env_name=env, secrets_dir=secrets_dir)

        # Dry run mode
        if dry_run:
            console.print("\n[yellow]DRY RUN MODE - No changes will be made[/yellow]\n")

            file_patterns = list(files) if files else None
            from infrafoundry.core.secrets.rotation import SecretsRotator

            rotator = SecretsRotator(secrets_dir=secrets_dir)
            encrypted_files = rotator.get_encrypted_files(file_patterns)

            console.print("[cyan]Files that would be rotated:[/cyan]")
            for f in encrypted_files:
                console.print(f"  • {f.name}")

            console.print(f"\n[cyan]Total files:[/cyan] {len(encrypted_files)}")

            if generate_new_key:
                console.print("\n[cyan]Action:[/cyan] Generate new age key")
            else:
                console.print(f"\n[cyan]Action:[/cyan] Use key from {new_key_file}")

            console.print("\n[yellow]Run without --dry-run to perform rotation[/yellow]")
            return

        # Perform rotation
        console.print("\n[bold]Starting rotation...[/bold]")

        result = secret_manager.rotate_secrets(
            new_key_file=new_key_file,
            generate_new_key=generate_new_key,
            file_patterns=list(files) if files else None,
            verify=not no_verify,
            keep_backup=not no_backup,
        )

        if result["success"]:
            console.print("\n[green]✓[/green] Secrets rotation completed successfully!\n")

            console.print("[cyan]Files rotated:[/cyan]")
            for filename in result["files_rotated"]:
                console.print(f"  • {filename}")

            console.print(f"\n[cyan]New public key:[/cyan] {result['new_public_key']}")

            if result.get("backup_path"):
                console.print(f"[cyan]Backup location:[/cyan] {result['backup_path']}")

            console.print("\n[bold yellow]IMPORTANT NEXT STEPS:[/bold yellow]")
            console.print("1. Update SOPS_AGE_KEY_FILE environment variable to point to new key")
            console.print("2. Test decryption with new key:")
            console.print(f"   export SOPS_AGE_KEY_FILE={secrets_dir}/age.key.new")
            console.print(f"   infra secrets decrypt envs/{env}/secrets.yaml")
            console.print("3. Securely delete or archive the old key")
            console.print("4. Distribute new key to team members (if applicable)")

            if generate_new_key:
                new_key_path = secrets_dir / "age.key.new"
                console.print(f"\n[cyan]New key saved to:[/cyan] {new_key_path}")
                console.print(
                    "[yellow]Rename to 'age.key' after testing:[/yellow] "
                    f"mv {new_key_path} {secrets_dir}/age.key"
                )

        else:
            console.print("\n[red]✗[/red] Secrets rotation failed\n")
            if result.get("errors"):
                for error in result["errors"]:
                    console.print(f"[red]Error:[/red] {error}")

    except click.ClickException:
        raise
    except SecretError as exc:
        raise_cli_error("Rotation failed", exc)
    except InfraFoundryError as exc:
        raise_cli_error("Rotation failed", exc)
    except Exception as exc:
        raise_cli_error("Rotation failed", exc)


def _host_key_candidates(
    resources: list[ResourceConfig], packages: tuple[str, ...]
) -> list[ResourceConfig]:
    """Return the VMs and OCI instances that set ``ssh_host_key``, limited to the named packages."""
    from infrafoundry.core.ssh_host_keys import HOST_KEY_FIELD

    wanted = set(packages)
    found: list[ResourceConfig] = []
    for resource in resources:
        if (
            resource.type not in ("vm", "instance")
            or (resource.config or {}).get(HOST_KEY_FIELD) is None
        ):
            continue
        if wanted and not ({resource.package_path, resource.package_name} & wanted):
            continue
        found.append(resource)
    return found


@secrets.command("host-keys")
@click.option("--env", "-e", required=True, help="Environment name (e.g., dev, prod)")
@click.option(
    "--package",
    "packages",
    multiple=True,
    help="Limit to a package (its path under the environment or its name). Repeatable.",
)
@click.option(
    "--regenerate",
    "regenerate",
    multiple=True,
    help=(
        "Replace the recorded key of a VM that is not deployed; for a VM pinned while "
        "deployed, run it after destroying the VM and before rebuilding it. For an OpenWrt "
        "device, name the device: its key is scanned again and replaces the recorded one. "
        "Repeatable."
    ),
)
@click.option("--dry-run", is_flag=True, help="Show what would be done without changing anything")
@with_orchestrator("Host key setup failed")
def secrets_host_keys(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    packages: tuple[str, ...],
    regenerate: tuple[str, ...],
    dry_run: bool,
) -> None:
    """Pin SSH host keys for the VMs and OCI instances that blueprints build.

    For each VM or instance that sets ``ssh_host_key``, records a host key in its package's SOPS
    ``secrets.yaml`` under ``variables.ssh_host_keys.<name>``, or, with ``secret_store: bitwarden``
    in ``settings.yaml``, in the vault item ``<item_prefix><env>/ssh-host-key/<name>``.
    A VM that is not deployed
    gets a generated key pair, which cloud-init installs at first boot. A VM that is
    already deployed is pinned: the key it presents now is recorded and the VM is not
    changed. A VM with a recorded key is skipped. Only fingerprints are printed.

    Also records the ed25519 host key of every OpenWrt device declared under
    ``provider_settings.openwrt`` in the environment's ``secrets.yaml`` under
    ``ssh_host_keys.openwrt.<device>`` (or the vault item
    ``<item_prefix><env>/ssh-host-key/openwrt/<device>``), trust on first use from this machine.
    A device with a
    recorded key is skipped unless named in ``--regenerate``; ``--package`` skips devices.

    Run it once before the first apply, and once after upgrading a package that now sets
    ``ssh_host_key``.

    Examples:

        # Record keys for every package in dev
        foundry secrets host-keys --env dev

        # Show what would be done
        foundry secrets host-keys --env dev --dry-run

        # Re-pin an OpenWrt device after a reset or reinstall
        foundry secrets host-keys --env dev --regenerate office

        # After destroying a pinned VM, replace its key before the rebuild
        foundry secrets host-keys --env dev --regenerate aiqum-01
    """
    config_manager = orchestrator.config_manager
    all_resources = config_manager.get_all_resources_all_providers(env)
    candidates = _host_key_candidates(all_resources, packages)
    devices = [] if packages else _openwrt_device_actions(config_manager, env, regenerate)
    unknown = sorted(set(regenerate) - {r.name for r in candidates} - {d.name for d in devices})
    if unknown:
        raise click.ClickException(
            "--regenerate names no VM or instance that sets ssh_host_key and no OpenWrt "
            f"device: {', '.join(unknown)}"
        )
    if not candidates and not devices:
        console.info("No VM or instance sets ssh_host_key; nothing to do.")
        return

    env_config = config_manager.load_environment(env)
    try:
        store = build_generated_store(env_config, env, config_manager.base_dir, SecretsWriter())
    except SecretError as exc:
        raise click.ClickException(str(exc)) from None
    # Vault items are keyed by resource name across the environment; SOPS keeps one per package.
    shared: set[str] = set()
    if uses_secret_backend(env_config):
        names = [r.name for r in candidates]
        shared = {n for n in names if names.count(n) > 1}

    plan = host_key_store.plan_actions(
        candidates, deployment_state(orchestrator.state_manager, env), regenerate
    )
    failed = _record_openwrt_keys(store, config_manager, env, devices, dry_run)
    for item in plan:
        resource = item.resource
        label = f"{resource.name} ({resource.package_path})"
        if item.action is host_key_store.HostKeyAction.SKIP:
            console.print(f"skipped   {label}: {item.reason}", markup=False)
            continue
        if item.action is host_key_store.HostKeyAction.REFUSE:
            console.print(f"refused   {label}: {item.reason}", markup=False)
            failed = True
            continue
        if resource.name in shared:
            console.print(
                f"refused   {label}: another package declares '{resource.name}'; "
                "secret store items are keyed by resource name",
                markup=False,
            )
            failed = True
            continue
        if dry_run:
            verb = "pin" if item.action is host_key_store.HostKeyAction.PIN else "generate"
            console.print(f"would {verb}   {label}", markup=False)
            continue
        try:
            outcome = _apply_host_key_action(item, store)
        except (SecretError, ValueError) as exc:
            console.print(f"failed    {label}: {exc}", markup=False)
            failed = True
            continue
        console.print(f"{outcome}   {label}", markup=False)
    if failed:
        sys.exit(1)


@dataclass(frozen=True)
class _OpenWrtDevice:
    """One declared OpenWrt device and what ``host-keys`` does for it."""

    name: str
    address: str
    port: int
    recorded: bool
    forced: bool
    problem: str = ""


def _openwrt_device_actions(
    config_manager: Any, env: str, regenerate: tuple[str, ...]
) -> list[_OpenWrtDevice]:
    """List the OpenWrt devices declared for ``env`` (#1849); empty without any."""
    from infrafoundry.providers.openwrt.devices import devices_declared
    from infrafoundry.providers.openwrt.host_keys import device_key_name
    from infrafoundry.providers.openwrt.settings import (
        PROVIDER_NAME,
        load_settings,
    )

    env_config = config_manager.load_environment(env)
    raw = env_config.provider_settings.get(PROVIDER_NAME) if env_config else None
    if not raw or not isinstance(raw, dict):
        return []
    if devices_declared(raw):
        ids = [
            instance_provider_id(PROVIDER_NAME, name, env_config.provider_settings)
            for name in declared_instances(PROVIDER_NAME, env_config.provider_settings)
        ]
    else:
        ids = [PROVIDER_NAME]
    found: list[_OpenWrtDevice] = []
    for provider_id in ids:
        name = device_key_name(raw, provider_id)
        try:
            settings = load_settings(config_manager.base_dir, env, provider_id)
        except (InfraFoundryError, ValueError) as exc:
            found.append(_OpenWrtDevice(name, "", 22, False, name in regenerate, str(exc)))
            continue
        found.append(
            _OpenWrtDevice(
                name,
                settings.address,
                settings.ssh_port,
                settings.ssh_host_key is not None,
                name in regenerate,
            )
        )
    return found


def _record_openwrt_keys(
    store: GeneratedSecretStore,
    config_manager: Any,
    env: str,
    devices: list[_OpenWrtDevice],
    dry_run: bool,
) -> bool:
    """Pin each OpenWrt device's key into the secret store; return whether one failed."""
    failed = False
    for device in devices:
        label = f"openwrt {device.name}"
        if device.problem:
            console.print(f"failed    {label}: {device.problem}", markup=False)
            failed = True
            continue
        if device.recorded and not device.forced:
            console.print(f"skipped   {label}: key already recorded", markup=False)
            continue
        if dry_run:
            console.print(f"would pin   {label}", markup=False)
            continue
        try:
            public = host_key_store.scan_public_key(device.address, None, port=device.port)
            store.write_device_host_key(device.name, {"ed25519_public": public})
            fingerprint = host_key_store.fingerprint(public)
        except (SecretError, ValueError) as exc:
            console.print(f"failed    {label}: {exc}", markup=False)
            failed = True
            continue
        console.print(f"pinned    {label} {fingerprint}", markup=False)
    return failed


def _apply_host_key_action(item: host_key_store.PlannedAction, store: GeneratedSecretStore) -> str:
    """Record one VM's host key and return the line to print (a fingerprint, never a key)."""
    from infrafoundry.core.ssh_host_keys import host_key_config

    resource = item.resource
    if item.action is host_key_store.HostKeyAction.PIN:
        spec = host_key_config(resource)
        address = spec.address if spec else resource.name
        jumphost = str((resource.package_variables or {}).get("jumphost", "")).strip() or None
        public = host_key_store.scan_public_key(address, jumphost)
        store.write_host_key(resource, {"ed25519_public": public})
        return f"pinned    {host_key_store.fingerprint(public)}"
    private, public = host_key_store.generate_keypair(resource.name)
    store.write_host_key(resource, {"ed25519_private": private, "ed25519_public": public})
    return f"generated {host_key_store.fingerprint(public)}"


@secrets.command("migrate")
@click.option("--env", "-e", required=True, help="Environment name (e.g., dev, prod)")
@click.option("--dry-run", is_flag=True, help="Show what would be done without changing anything")
@with_orchestrator("Secrets migration failed")
def secrets_migrate(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    dry_run: bool,
) -> None:
    """Move generated secrets from SOPS files into the configured secret backend.

    Moves the certificates (``variables.acme_certificates``) and VM host keys
    (``variables.ssh_host_keys``) of the package ``secrets.yaml`` files, and the ACME accounts
    (``acme.accounts``) and OpenWrt device keys (``ssh_host_keys.openwrt``) of the
    environment's ``secrets.yaml``, into vault items under ``secret_store.item_prefix``.
    Each item is written, read back and compared before its SOPS entry is removed with
    ``sops unset``. Nothing is reissued. A vault item that already equals the SOPS entry
    only has the SOPS entry removed; a different one is a conflict and nothing changes.
    Values are never printed.

    Needs ``secret_store.backend`` other than ``sops`` in ``settings.yaml``. Commit the
    config repo afterwards.

    Examples:

        # Show what would move
        foundry secrets migrate --env prod --dry-run

        # Move it
        foundry secrets migrate --env prod
    """
    from infrafoundry.core.generated_secrets import BackendGeneratedStore
    from infrafoundry.core.generated_secrets_migration import (
        collect_entries,
        plan_migration,
        run_migration,
    )
    from infrafoundry.core.secrets.providers.sops import SopsSecretProvider

    config_manager = orchestrator.config_manager
    env_config = config_manager.load_environment(env)
    if not uses_secret_backend(env_config):
        raise click.ClickException(
            "secrets migrate needs secret_store.backend other than 'sops' in settings.yaml; "
            "there is nowhere to move the secrets to."
        )
    try:
        store = build_generated_store(env_config, env, config_manager.base_dir, SecretsWriter())
        if not isinstance(store, BackendGeneratedStore):
            raise SecretError("secret_store does not select a secret backend")
        provider = SopsSecretProvider()
        collected = collect_entries(
            config_manager.base_dir / env,
            store,
            provider.load_secret,
            rel_to=config_manager.base_dir,
        )
        vault = store.stored_items() if collected.entries else {}
    except SecretError as exc:
        raise click.ClickException(str(exc)) from None

    planned = plan_migration(collected.entries, vault)
    reports = collected.reports + run_migration(
        planned, store, SecretsWriter(), dry_run=dry_run, rel_to=config_manager.base_dir
    )
    if not reports:
        console.info("Nothing to migrate: no generated secrets are left in SOPS.")
        return
    for report in reports:
        reason = f": {report.reason}" if report.reason else ""
        console.print(f"{report.outcome:<9} {report.label}{reason}", markup=False)
    bad = {"failed", "conflict", "refused"}
    failed = any(r.outcome in bad for r in reports)
    changed = any(r.outcome in ("moved", "removed") for r in reports)
    if dry_run:
        console.print("Dry run: nothing was written or removed.", markup=False)
    elif changed:
        console.print(
            "Commit the config repo: the entries were removed from the SOPS files.", markup=False
        )
    if failed:
        sys.exit(1)


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _read_secret_value() -> str:
    """Read a secret from a hidden prompt (terminal) or from stdin (pipe)."""
    if _stdin_is_tty():
        return str(click.prompt("Value", hide_input=True, confirmation_prompt=True))
    text = sys.stdin.read()
    return text.removesuffix("\n").removesuffix("\r")


@secrets.command("set")
@click.option("--env", "-e", required=True, help="Environment name (e.g., dev, prod)")
@click.argument("file", metavar="FILE|SECRET_URI")
@click.argument("key_path", required=False)
@click.option("--no-commit", is_flag=True, help="Change the file but do not commit it")
@click.option("--dry-run", is_flag=True, help="Run the checks without writing or committing")
@with_orchestrator("Secrets set failed")
def secrets_set(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    file: str,
    key_path: str | None,
    no_commit: bool,
    dry_run: bool,
) -> None:
    """Set one secret value in a SOPS-encrypted file, or one field of a backend item.

    FILE is relative to the environment directory. KEY_PATH is dotted. The value is never an
    argument: it is read from a hidden prompt on a terminal, or from stdin when piped. It is
    stored as a string and never printed.

    The environment is validated offline after the change, which is reverted if validation
    fails. Otherwise only that file is committed. Nothing is ever pushed. Plain files are
    refused: use ``foundry config set``.

    With a ``secret://<backend>/<key>`` reference instead of FILE KEY_PATH, one field of an
    existing item in a writable secret backend is set. The value is read back and compared;
    nothing is committed (the backend keeps the item history) and ``--no-commit`` is ignored.

    Examples:

        foundry secrets set --env test secrets.yaml variables.admin_password

        printf '%s' "$VALUE" | foundry secrets set --env test secret://bitwarden/app-db/password

        printf '%s' "$VALUE" | foundry secrets set --env test pkg/secrets.yaml variables.token
    """
    if file.startswith("secret://"):
        if key_path is not None:
            raise click.UsageError("a secret:// reference takes no KEY_PATH")
        _set_backend_secret(orchestrator, env, file, dry_run)
        return
    if key_path is None:
        raise click.UsageError("Missing argument 'KEY_PATH'.")
    editor = build_editor(orchestrator, env)
    secret = None if dry_run else _read_secret_value()
    run_edit(
        lambda: editor.set_secret_value(
            file, key_path, secret, commit=not no_commit, dry_run=dry_run
        ),
        show_diff=False,
    )


def _set_backend_secret(orchestrator: Orchestrator, env: str, uri: str, dry_run: bool) -> None:
    """Set one field of a secret-backend item, or report what a dry run would do."""
    try:
        with build_backend_editor(orchestrator, env) as editor:
            target = editor.target(uri)
            if not target.referenced:
                console.print(
                    f"Warning: no config in environment '{env}' references {uri}; "
                    "setting it anyway.",
                    markup=False,
                )
            if dry_run:
                state = editor.inspect(target)
                action = "set" if state.field_exists else "add"
                console.print(
                    f"Dry run: would {action} {uri} in backend '{target.backend}' "
                    f"(item exists: yes, field exists: {'yes' if state.field_exists else 'no'}). "
                    "Nothing was read or written.",
                    markup=False,
                )
                return
            editor.write(target, _read_secret_value())
    except ConfigEditError as exc:
        raise click.ClickException(str(exc)) from None
    console.print(
        f"Set {uri} in backend '{target.backend}'. No commit: the config repository is "
        "unchanged; the backend's item history is the record.",
        markup=False,
    )
