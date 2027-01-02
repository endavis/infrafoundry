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
from infrafoundry.core.secrets.age_key_manager import (
    create_sops_config,
    generate_key_file,
    public_keys,
)
from infrafoundry.core.secrets.rotation import SecretsRotator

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
    """Create an age key and the .sops.yaml that encrypts for it.

    Both go into the directory of the key file. An existing key is kept: when only .sops.yaml
    is missing, it is written for that key. An existing .sops.yaml is never changed.
    """
    if key_file:
        key_path = Path(key_file)
    else:
        ctx_config_dir = ctx.obj.get("config_dir") if ctx and ctx.obj else None
        base_dir = Path(ctx_config_dir) if ctx_config_dir else None
        if not base_dir:
            config_repo = os.getenv("INFRAFOUNDRY_CONFIG_REPO")
            base_dir = Path(config_repo) if config_repo else Path.cwd()

        key_path = base_dir / "envs" / "age.key"

    sops_config = key_path.parent / ".sops.yaml"
    try:
        if key_path.exists():
            console.warning(f"Key file already exists: {key_path}")
            if sops_config.exists():
                return
            public_key = public_keys(key_path, subprocess.run)[0]
        else:
            public_key = generate_key_file(key_path, subprocess.run)
            console.success(f"Created age key: {key_path}")

        if sops_config.exists():
            console.warning(f"{sops_config} already exists and was not changed.")
            console.info(f"Add this public key to its rules: {public_key}")
        else:
            # Call directly: SecretManager requires SOPS_AGE_KEY_FILE.
            create_sops_config(key_path.parent, public_key)
            console.success(f"Created .sops.yaml with public key: {public_key}")
    except (SecretError, OSError) as exc:
        raise_cli_error("Secrets initialization failed", exc)

    console.info("Add to .env:")
    console.info(f"SOPS_AGE_KEY_FILE={key_path}")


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
    help="Generate a new age key under ~/.infrafoundry/age-keys (outside the config repo)",
)
@click.option(
    "--files",
    multiple=True,
    help=(
        "Only rotate SOPS files matching this glob, relative to the environment directory "
        "(e.g., 'secrets.yaml' or 'packages/*/secrets.yaml'). Can be given multiple times."
    ),
)
@click.option(
    "--no-verify",
    is_flag=True,
    help="Skip the decrypt checks after re-encryption (recipient checks still run)",
)
@click.option(
    "--no-backup",
    is_flag=True,
    help="Delete the backup of the old files after a successful rotation",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Show what would be rotated without changing or creating anything",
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
    """Rotate an environment's SOPS files to a new age key.

    Every SOPS-encrypted file under envs/<env> (packages included, any format) is
    re-encrypted with `sops rotate`, which also creates a new data key. The old key is
    envs/<env>/age.key, else the file SOPS_AGE_KEY_FILE names. In the governing .sops.yaml
    rule only the old recipient is replaced by the new one; other recipients, rules and
    comments stay. Plain files are left alone.

    If that rule also governs files outside the environment, those are rotated too and
    listed. The command never commits.

    The rotation:
    1. Plans (nothing is created or changed if a check refuses).
    2. Re-encrypts each file to a temporary copy and checks it: the new key decrypts it to
       the same content, the old key no longer does.
    3. Backs up the old files, then swaps the new ones and .sops.yaml in.
    4. Verifies the result.

    On any failure every file and .sops.yaml is restored byte for byte. The old key file
    is never deleted or overwritten.

    Examples:

        # Generate a new key and rotate every SOPS file of the dev environment
        infra secrets rotate --env dev --generate-new-key

        # Rotate with an existing new key file
        infra secrets rotate --env prod --new-key-file /path/to/new_age.key

        # Rotate specific files only
        infra secrets rotate --env dev --generate-new-key --files secrets.yaml

        # Show the plan only
        infra secrets rotate --env dev --generate-new-key --dry-run

    After a rotation, make the new key the one the environment uses, review and commit the
    changes, and distribute the new key. Old git history is still readable with the old
    key, so after a compromise the secrets themselves must also be changed.
    """
    try:
        if not generate_new_key and not new_key_file:
            raise click.ClickException("Must specify either --new-key-file or --generate-new-key")

        if generate_new_key and new_key_file:
            raise click.ClickException("Cannot specify both --new-key-file and --generate-new-key")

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

        rotator = SecretsRotator(secrets_dir=secrets_dir)
        patterns = list(files) if files else None

        if dry_run:
            plan = rotator.plan(new_key_file, generate_new_key, patterns)
            console.print("\n[yellow]DRY RUN MODE - No changes will be made[/yellow]\n")
            console.print(f"[cyan]Old key file:[/cyan] {plan.old_key_file}")
            if generate_new_key:
                console.print(f"[cyan]Action:[/cyan] generate a new key at {plan.new_key_file}")
            else:
                console.print(f"[cyan]Action:[/cyan] use the key in {new_key_file}")
            console.print("\n[cyan]Files that would be rotated:[/cyan]")
            for planned in plan.to_rotate:
                suffix = "" if planned.in_env else "  (outside the environment)"
                console.print(f"  - {rotator.display(planned.path)}{suffix}")
            if plan.outside:
                console.print(_OUTSIDE_NEEDS_KEY)
            console.print(f"[cyan]Total files:[/cyan] {len(plan.to_rotate)}")
            if plan.config_edits:
                console.print("\n[cyan].sops.yaml rules that would change:[/cyan]")
                for edit in plan.config_edits:
                    console.print(f"  - {rotator.describe_rule(edit)}")
            _print_rotation_notes(
                [rotator.display(p) for p in plan.already_done],
                [rotator.display(p) for p in plan.left_behind],
                [rotator.describe_rule(r) for r in plan.rules_left],
                [rotator.display(p) for p in plan.unreadable],
                env,
            )
            console.print("\n[yellow]Run without --dry-run to perform rotation[/yellow]")
            return

        console.print("\n[bold]Starting rotation...[/bold]")
        result = rotator.rotate(
            new_key_file=new_key_file,
            generate_new_key=generate_new_key,
            file_patterns=patterns,
            verify=not no_verify,
            keep_backup=not no_backup,
        )

        notes = (
            result["already_done"],
            result["left_behind"],
            result["rules_left"],
            result["unreadable"],
            env,
        )
        if not any(result[key] for key in ("files_rotated", "outside_files", "config_files")):
            console.print("\n[green]✓[/green] Nothing to rotate: the files are already done.")
            _print_rotation_notes(*notes)
            return

        console.print("\n[green]✓[/green] Secrets rotation completed successfully!\n")
        if result["files_rotated"]:
            console.print("[cyan]Files rotated:[/cyan]")
        for filename in result["files_rotated"]:
            console.print(f"  - {filename}")
        if result["outside_files"]:
            console.print("[cyan]Files rotated outside the environment:[/cyan]")
            for filename in result["outside_files"]:
                console.print(f"  - {filename} (outside the environment)")
            console.print(_OUTSIDE_NEEDS_KEY)
        if result["config_files"]:
            console.print("[cyan].sops.yaml changed:[/cyan]")
            for filename in result["config_files"]:
                console.print(f"  - {filename}")
        console.print(f"\n[cyan]New public key:[/cyan] {result['new_public_key']}")
        if result.get("backup_path"):
            console.print(f"[cyan]Backup of the old files:[/cyan] {result['backup_path']}")
        _print_rotation_notes(*notes)

        key_path = result["new_key_file"]
        console.print("\n[bold yellow]NEXT STEPS:[/bold yellow]")
        console.print(
            f"1. The new key is {key_path}. Make it the key this environment uses:",
            soft_wrap=True,
        )
        console.print(
            f"   cp {key_path} {secrets_dir}/age.key   (after archiving the old one)",
            soft_wrap=True,
        )
        console.print("   or: export SOPS_AGE_KEY_FILE=" + str(key_path), soft_wrap=True)
        console.print(
            "   The old key was not touched; keep it until you are sure nothing needs it."
        )
        console.print("2. Review and commit the changed files (nothing was committed):")
        console.print("   git status && git diff --stat")
        console.print("3. Test: infra secrets decrypt on one rotated file with the new key.")
        console.print("4. Distribute the new key to everyone who deploys this environment.")
        console.print("5. Delete the backup once the result is committed and tested.")
        console.print(
            "[yellow]The old key still reads the old git history. After a key compromise, "
            "change the secrets themselves too.[/yellow]"
        )

    except click.ClickException:
        raise
    except SecretError as exc:
        raise_cli_error("Rotation failed", exc)
    except InfraFoundryError as exc:
        raise_cli_error("Rotation failed", exc)
    except Exception as exc:
        raise_cli_error("Rotation failed", exc)


_OUTSIDE_NEEDS_KEY = (
    "[yellow]The environments of the files outside this one need the new key too: replace "
    "their age.key, or they can no longer decrypt these files.[/yellow]"
)


def _print_rotation_notes(
    already_done: list[str],
    left_behind: list[str],
    rules_left: list[str],
    unreadable: list[str],
    env: str,
) -> None:
    """Print what a rotation skipped, left behind or could not judge."""
    if unreadable:
        console.print(
            "\n[bold yellow]NOT rotated, because their SOPS data could not be read:[/bold yellow]"
        )
        for name in unreadable:
            console.print(f"  - {name}", markup=False)
        console.print("Check these by hand; the old key may still decrypt them.")
    if rules_left:
        console.print("\n[yellow].sops.yaml rules that still list the old key:[/yellow]")
        for name in rules_left:
            console.print(f"  - {name}", markup=False)
        console.print("Files created under these rules are encrypted for the old key.")
    if already_done:
        console.print("\n[cyan]Already encrypted for the new key (skipped):[/cyan]")
        for name in already_done:
            console.print(f"  - {name}")
    if left_behind:
        console.print("\n[yellow]Still encrypted for the old key (not selected):[/yellow]")
        for name in left_behind:
            console.print(f"  - {name}")
        console.print(
            f"Finish with: infra secrets rotate --env {env} --new-key-file <new key> "
            "(without --files)"
        )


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
@click.option(
    "--create",
    is_flag=True,
    help="Create the backend item if it is missing (secret:// references only)",
)
@with_orchestrator("Secrets set failed")
def secrets_set(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    file: str,
    key_path: str | None,
    no_commit: bool,
    dry_run: bool,
    create: bool = False,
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
    A missing item is refused unless ``--create`` is given, which creates it as a login holding
    the one field.

    Examples:

        foundry secrets set --env test secrets.yaml variables.admin_password

        printf '%s' "$VALUE" | foundry secrets set --env test secret://bitwarden/app-db/password

        printf '%s' "$VALUE" | foundry secrets set --env test secret://bitwarden/app/key --create

        printf '%s' "$VALUE" | foundry secrets set --env test pkg/secrets.yaml variables.token
    """
    if file.startswith("secret://"):
        if key_path is not None:
            raise click.UsageError("a secret:// reference takes no KEY_PATH")
        _set_backend_secret(orchestrator, env, file, dry_run, create)
        return
    if create:
        raise click.UsageError("--create applies only to a secret:// reference")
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


def _set_backend_secret(
    orchestrator: Orchestrator, env: str, uri: str, dry_run: bool, create: bool
) -> None:
    """Set one field of a secret-backend item, or report what a dry run would do."""
    try:
        with build_backend_editor(orchestrator, env) as editor:
            target = editor.target(uri, create=create)
            if not target.referenced:
                console.print(
                    f"Warning: no config in environment '{env}' references {uri}; "
                    "setting it anyway.",
                    markup=False,
                )
            if dry_run:
                state = editor.inspect(target)
                if not state.item_exists:
                    item = target.key.rsplit("/", 1)[0]
                    console.print(
                        f"Dry run: would create item '{item}' with {uri} in backend "
                        f"'{target.backend}' (item exists: no, field exists: no). "
                        "Nothing was read or written.",
                        markup=False,
                    )
                    return
                action = "set" if state.field_exists else "add"
                console.print(
                    f"Dry run: would {action} {uri} in backend '{target.backend}' "
                    f"(item exists: yes, field exists: {'yes' if state.field_exists else 'no'}). "
                    "Nothing was read or written.",
                    markup=False,
                )
                return
            result = editor.write(target, _read_secret_value())
    except ConfigEditError as exc:
        raise click.ClickException(str(exc)) from None
    done = "Set"
    if result.created:
        done = f"Created item '{target.key.rsplit('/', 1)[0]}' and set"
    console.print(
        f"{done} {uri} in backend '{target.backend}'. No commit: the config repository is "
        "unchanged; the backend's item history is the record.",
        markup=False,
    )
