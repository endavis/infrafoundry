"""Manage Terraform backend configuration and state management."""

import sys

import click
from rich.console import Console as RichConsole
from rich.markup import escape
from rich.table import Table

from infrafoundry.core.backend_migration import BackendMigrator, ProviderMigration
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.backend_config import BackendConfig, BackendType
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.runners.terraform_runner import TerraformRunner

from ...decorators import with_orchestrator
from ...utils import console


def _create_backend_group() -> click.Group:
    """Create the backend command group."""

    @click.group()
    def backend() -> None:
        """Manage Terraform backend configuration (validate, migrate)."""

    return backend


# Create the backend group
_backend = _create_backend_group()


@_backend.command("validate")
@click.option("--env", "-e", required=True, help="Environment name")
@click.pass_context
def _backend_validate(ctx: click.Context, env: str) -> None:
    """Validate backend configuration for an environment.

    Checks backend configuration completeness, field requirements,
    and locking support. Does not test actual backend connectivity.

    Examples:

        # Validate backend configuration for prod environment
        infra backend validate --env prod

        # Validate dev environment backend
        infra backend validate -e dev
    """
    try:
        config_dir = (ctx.obj or {}).get("config_dir", ".")
        config_manager = ConfigManager(config_dir)

        console.print(f"[bold]Validating backend configuration for environment: {env}[/bold]\n")

        # Load environment configuration
        try:
            env_config = config_manager.load_environment(env)
        except FileNotFoundError:
            console.print(f"[red]✗[/red] Environment not found: {env}")
            sys.exit(1)

        # Check if backend is configured
        if not env_config.backend:
            console.print("[yellow]⚠[/yellow]  No backend configured (using local default)")
            console.print("\n[dim]Local backend does not support state locking.[/dim]")
            sys.exit(0)

        backend_config = env_config.backend

        console.print(f"[cyan]Backend Type:[/cyan] {backend_config.type.value}")

        # Validate backend configuration
        is_valid, error = backend_config.validate_backend()

        if not is_valid:
            console.print("\n[red]✗[/red] Backend configuration is invalid:")
            console.print(f"  [red]{error}[/red]")
            sys.exit(1)

        console.print("[green]✓[/green] Backend configuration is valid")

        # Display backend details
        backend_dict = backend_config.get_backend_config()
        console.print("\n[bold]Configuration:[/bold]")

        if backend_config.type.value == "s3":
            console.print(f"  Bucket: {backend_dict.get('bucket')}")
            console.print(f"  Key: {backend_dict.get('key')}")
            console.print(f"  Region: {backend_dict.get('region')}")
            console.print(f"  Encryption: {backend_dict.get('encrypt', True)}")
            console.print(f"  Lock File: {backend_dict.get('use_lockfile', False)}")
            if backend_dict.get("dynamodb_table"):
                console.print(f"  DynamoDB Table: {backend_dict.get('dynamodb_table')}")
            if backend_dict.get("kms_key_id"):
                console.print(f"  KMS Key: {backend_dict.get('kms_key_id')}")

        elif backend_config.type.value == "gcs":
            console.print(f"  Bucket: {backend_dict.get('bucket')}")
            console.print(f"  Prefix: {backend_dict.get('prefix')}")
            if backend_dict.get("credentials"):
                console.print(f"  Credentials: {backend_dict.get('credentials')}")

        elif backend_config.type.value == "azurerm":
            console.print(f"  Resource Group: {backend_dict.get('resource_group_name')}")
            console.print(f"  Storage Account: {backend_dict.get('storage_account_name')}")
            console.print(f"  Container: {backend_dict.get('container_name')}")
            console.print(f"  Key: {backend_dict.get('key')}")
            console.print(f"  Azure AD Auth: {backend_dict.get('use_azuread_auth', False)}")

        elif backend_config.type.value == "postgres":
            console.print(f"  Connection String: {backend_dict.get('conn_str')}")
            console.print(f"  Schema: {backend_dict.get('schema_name')}")

        elif backend_config.type.value == "remote":
            console.print(f"  Organization: {backend_dict.get('organization')}")
            workspaces = backend_dict.get("workspaces", {})
            if "name" in workspaces:
                console.print(f"  Workspace: {workspaces['name']}")
            elif "prefix" in workspaces:
                console.print(f"  Workspace Prefix: {workspaces['prefix']}")
            if backend_dict.get("hostname"):
                console.print(f"  Hostname: {backend_dict.get('hostname')}")

        # State locking information
        supports_locking = backend_config.supports_locking()
        console.print("\n[bold]State Locking:[/bold]")

        if supports_locking:
            console.print("  [green]✓[/green] Enabled")

            if backend_config.type.value == "s3":
                if backend_dict.get("use_lockfile"):
                    console.print("  [dim]Using S3 lock file (use_lockfile)[/dim]")
                if backend_dict.get("dynamodb_table"):
                    console.print(
                        f"  [dim]Using DynamoDB table: {backend_dict['dynamodb_table']}[/dim]"
                    )
                    if not backend_dict.get("use_lockfile"):
                        console.print(
                            "  [dim]Note: DynamoDB locking is deprecated in Terraform; "
                            "prefer use_lockfile[/dim]"
                        )
            elif backend_config.type.value in {"gcs", "azurerm", "postgres", "remote"}:
                console.print("  [dim]Native backend locking support[/dim]")
        else:
            console.print("  [yellow]✗[/yellow] Not supported")
            console.print(
                "  [dim]State locking prevents concurrent modifications in team environments[/dim]"
            )

        # Recommendations
        if not supports_locking and backend_config.type.value != "local":
            console.print("\n[yellow]Recommendation:[/yellow]")
            if backend_config.type.value == "s3":
                console.print(
                    "  Set `use_lockfile: true` (Terraform 1.10+) or `dynamodb_table` "
                    "to enable state locking for the S3 backend"
                )
            else:
                console.print(
                    "  Consider using a backend with locking support for team collaboration"
                )

        console.print("\n[green]✓[/green] Backend validation completed successfully")

    except Exception as e:
        console.print(f"[red]Error validating backend:[/red] {e}")
        sys.exit(1)


@_backend.command("migrate")
@click.option("--env", "-e", required=True, help="Environment name")
@click.option(
    "--from",
    "from_backend",
    type=click.Choice(["local", "s3", "gcs", "azurerm", "postgres", "remote"]),
    help="Source backend type (only 'local' is supported; the default)",
)
@click.option(
    "--to",
    "to_backend",
    type=click.Choice(["local", "s3", "gcs", "azurerm", "postgres", "remote"]),
    help="Target backend type (optional; must match the configured backend)",
)
@click.option(
    "--provider",
    "-P",
    "provider",
    multiple=True,
    help=(
        "Limit the migration to specific provider(s) (can be used multiple times). "
        "The state location of each provider is unchanged by the filter."
    ),
)
@click.option("--dry-run", is_flag=True, help="Show what would move without changing anything")
@click.option(
    "--auto-approve",
    is_flag=True,
    help="Skip confirmation prompt and migrate automatically",
)
@with_orchestrator("State backend migrate failed", require_env=True, load_credentials=True)
def _backend_migrate(
    _ctx: click.Context,
    orchestrator: Orchestrator,
    env: str,
    from_backend: str | None,
    to_backend: str | None,
    provider: tuple[str, ...],
    dry_run: bool,
    auto_approve: bool,
) -> None:
    """Move local Terraform state into the configured remote backend.

    For each provider that renders a backend and still holds local state, this:

    1. Renders backend.tf exactly as 'infra plan' does
    2. Backs up terraform.tfstate next to itself
    3. Runs 'terraform init -migrate-state -force-copy' to transfer state
    4. Verifies the remote lists the same resources, then removes the local file

    The run stops at the first failure; providers after it are not touched.
    Only local to remote is supported. Moving state between remote locations
    stays a manual 'terraform init -migrate-state'.

    Examples:

        # Preview what would move
        foundry state backend migrate --env prod --dry-run

        # Migrate local state to the configured remote backend
        foundry state backend migrate --env prod

        # Migrate one provider without a prompt
        foundry state backend migrate --env prod -P opnsense --auto-approve
    """
    if to_backend == "local":
        raise click.UsageError(
            "Migrating state back to the local backend is not supported; "
            "run 'terraform init -migrate-state' in the provider directory by hand."
        )
    if from_backend not in (None, "local"):
        raise click.UsageError(
            "Only local state can be migrated; moving state between remote backends "
            "stays a manual 'terraform init -migrate-state'."
        )

    env_config = orchestrator.config_manager.load_environment(env)
    backend = env_config.backend
    if not isinstance(backend, BackendConfig) or backend.type == BackendType.LOCAL:
        raise click.ClickException(
            f"No remote backend configured in settings.yaml for environment '{env}'."
        )
    if to_backend is not None and to_backend != backend.type.value:
        raise click.UsageError(
            f"--to {to_backend} does not match the configured backend '{backend.type.value}'."
        )
    is_valid, error = backend.validate_backend()
    if not is_valid:
        raise click.ClickException(f"Invalid backend configuration: {error}")

    runner = orchestrator.runner_registry.create_runner(
        env_config.iac_tool.value, console=RichConsole()
    )
    if not isinstance(runner, TerraformRunner):
        raise click.ClickException(
            f"The '{env_config.iac_tool.value}' runner cannot migrate Terraform state."
        )

    providers = orchestrator.backend_providers(env, list(provider) or None)
    migrator = BackendMigrator(runner, RichConsole())

    preview = migrator.run(providers, backend, dry_run=True)
    _print_migration_table(env, preview, dry_run=True)
    pending = [r for r in preview if r.status == "would_migrate"]
    if dry_run or not pending:
        failed = [r for r in preview if r.status == "failed"]
        if failed:
            raise click.ClickException(_failure_message(failed[0]))
        if dry_run:
            console.info("Dry run: nothing was changed.")
        else:
            console.info("Nothing to migrate.")
        return

    if not auto_approve and not click.confirm(
        f"Migrate local state of {len(pending)} provider(s) in environment '{env}' "
        f"to the {backend.type.value} backend?",
        default=False,
    ):
        console.warning("Migration cancelled.")
        return

    with orchestrator.environment_lock(env):
        results = migrator.run(providers, backend, dry_run=False)

    _print_migration_table(env, results, dry_run=False)
    failed = [r for r in results if r.status == "failed"]
    if failed:
        raise click.ClickException(_failure_message(failed[0]))
    console.success(
        f"Migrated {sum(r.status == 'migrated' for r in results)} provider(s). "
        f"Run 'foundry infra plan --env {env}' to confirm no changes are planned."
    )


def _failure_message(result: ProviderMigration) -> str:
    """Return the error text for a failed provider migration."""
    backup = f" Backup: {result.backup}." if result.backup else ""
    return (
        f"Migration of provider '{result.provider_id}' failed: {result.detail}{backup} "
        "Remaining providers were not touched."
    )


def _print_migration_table(env: str, results: list[ProviderMigration], *, dry_run: bool) -> None:
    """Print one row per provider migration result."""
    table = Table(title=f"State migration for '{env}'" + (" (dry run)" if dry_run else ""))
    table.add_column("Provider", style="cyan")
    table.add_column("Local resources", justify="right")
    table.add_column("Target")
    table.add_column("Status")
    table.add_column("Detail", overflow="fold")
    for r in results:
        table.add_row(r.provider_id, str(r.resources), r.location or "-", r.status, r.detail)
    console.print(table)
    # Backup paths are long and must stay copyable, so they are printed outside the table,
    # one unwrapped line each.
    for r in results:
        if r.backup is not None:
            console.print(
                f"Backup for {escape(r.provider_id)}: {escape(str(r.backup))}",
                soft_wrap=True,
                highlight=False,
            )


def register_commands(main_group: click.Group) -> None:
    """Register backend command group with main CLI."""
    main_group.add_command(_backend, name="backend")
