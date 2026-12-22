"""Command-line interface for InfraFoundry."""

import contextlib
import os
from pathlib import Path

import click
from dotenv import load_dotenv
from rich.console import Console

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config_env import apply_age_key_default, load_config_env
from infrafoundry.core.events import EventManager
from infrafoundry.core.orchestrator import Orchestrator, OrchestratorStrictConfig
from infrafoundry.core.paths import absolute_path, output_root

# Load environment variables
load_dotenv()

console = Console()


def _resolve_bool_option(option: bool | None, env_var: str) -> bool | None:
    """Resolve a boolean option from CLI flag or environment variable."""
    if option is not None:
        return option

    value = os.getenv(env_var)
    if value is None:
        return None

    return value.strip().lower() in {"1", "true", "yes", "on"}


def _build_strict_config(
    strict_mode: bool | None,
    fail_on_missing_secrets: bool | None,
    fail_on_missing_snippets: bool | None,
) -> OrchestratorStrictConfig | None:
    """Construct strict configuration based on CLI flags/environment."""
    strict_kwargs: dict[str, bool] = {}

    if (value := _resolve_bool_option(strict_mode, "INFRAFOUNDRY_STRICT_MODE")) is not None:
        strict_kwargs["strict_mode"] = value

    if (
        value := _resolve_bool_option(
            fail_on_missing_secrets, "INFRAFOUNDRY_FAIL_ON_MISSING_SECRETS"
        )
    ) is not None:
        strict_kwargs["fail_on_missing_secrets"] = value

    if (
        value := _resolve_bool_option(
            fail_on_missing_snippets, "INFRAFOUNDRY_FAIL_ON_MISSING_SNIPPETS"
        )
    ) is not None:
        strict_kwargs["fail_on_missing_snippets"] = value

    if not strict_kwargs:
        return None

    return OrchestratorStrictConfig(**strict_kwargs)


def _get_orchestrator(
    config_repo: Path | None = None,
    strict_config: OrchestratorStrictConfig | None = None,
) -> Orchestrator:
    """Create and configure orchestrator with all providers.

    Args:
        config_repo: Path to configuration repository
            (overrides INFRAFOUNDRY_CONFIG_REPO)
    """
    # Determine config directory
    if config_repo:
        config_dir = config_repo / "envs"
        config_manager = ConfigManager(base_dir=config_dir)
    else:
        config_manager = ConfigManager()

    # Create event manager with config repo path for script handler resolution
    event_manager = EventManager(config_base_dir=config_repo.resolve()) if config_repo else None

    root = output_root()

    # Create orchestrator (SecretManager is created per-operation now)
    orchestrator = Orchestrator(
        config_manager,
        event_manager=event_manager,
        strict_config=strict_config,
        output_dir=root,
        policy_dir=config_repo / "policies" if config_repo else None,
    )

    # Dynamically register available providers
    try:
        from infrafoundry.providers.proxmox import ProxmoxProvider

        orchestrator.register_provider(
            ProxmoxProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.oci import OCIProvider

        orchestrator.register_provider(
            OCIProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.opnsense import OPNsenseProvider

        orchestrator.register_provider(
            OPNsenseProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.kubernetes import KubernetesProvider

        orchestrator.register_provider(
            KubernetesProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.esxi import EsxiProvider

        orchestrator.register_provider(
            EsxiProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.tailscale import TailscaleProvider

        orchestrator.register_provider(
            TailscaleProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.aws import AWSProvider

        orchestrator.register_provider(
            AWSProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.host import HostProvider

        orchestrator.register_provider(
            HostProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.mikrotik import MikroTikProvider

        orchestrator.register_provider(
            MikroTikProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.openwrt import OpenWrtProvider

        orchestrator.register_provider(
            OpenWrtProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.qnap import QnapProvider

        orchestrator.register_provider(
            QnapProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.ontap import OntapProvider

        orchestrator.register_provider(
            OntapProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.aiqum import AiqumProvider

        orchestrator.register_provider(
            AiqumProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.omv import OmvProvider

        orchestrator.register_provider(
            OmvProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    try:
        from infrafoundry.providers.acme import AcmeProvider

        orchestrator.register_provider(
            AcmeProvider(
                config_dir=config_manager.base_dir,
                output_dir=root,
            )
        )
    except ImportError:
        pass

    return orchestrator


def _load_env_credentials(env_name: str, config_dir: Path | None = None) -> None:
    """Load environment-specific credentials and update os.environ.

    Automatically loads credentials from secrets/{env}/ directory if it exists.
    This allows each environment to have different credentials without manual
    environment variable management.

    Args:
        env_name: Environment name (dev, staging, prod, etc.)
        config_dir: Configuration directory (defaults to context config_dir)
    """
    from infrafoundry.core.credential_loader import CredentialLoader
    from infrafoundry.core.credential_loader.base_loader import CredentialLoaderError

    try:
        loader = CredentialLoader(config_dir=config_dir)
        loader.load_and_apply(env_name)
    except CredentialLoaderError as exc:
        # Silently fail - credentials might be in environment already
        if os.getenv("INFRAFOUNDRY_LOG_LEVEL") == "DEBUG":
            # stderr: stdout may carry json, yaml or file content.
            Console(stderr=True).print(f"[dim]Could not load env-specific credentials: {exc}[/dim]")


def _show_welcome(ctx: click.Context) -> None:
    """Display welcome message with getting-started guidance."""
    console.print()
    console.print("[bold cyan]InfraFoundry[/bold cyan] - Infrastructure automation framework")
    console.print()

    # Check configuration status
    config_dir = ctx.obj.get("config_dir")
    config_status = "not configured"
    env_count = 0

    if config_dir:
        config_status = str(config_dir)
        # An unreadable config repo shows 0 environments.
        with contextlib.suppress(Exception):
            config_manager = ConfigManager(base_dir=config_dir / "envs")
            env_count = len(config_manager.list_environments())
    elif config_repo := os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
        config_status = config_repo
        # An unreadable config repo shows 0 environments.
        with contextlib.suppress(Exception):
            config_manager = ConfigManager(base_dir=Path(config_repo) / "envs")
            env_count = len(config_manager.list_environments())

    # Display status
    console.print("[bold]Status:[/bold]")
    if config_dir or os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
        console.print(f"  Config repo: {config_status}")
        console.print(f"  Environments: {env_count} available")
    else:
        console.print("  [yellow]Config repo: not set[/yellow]")
        console.print("  [dim]Set INFRAFOUNDRY_CONFIG_REPO or use --config-dir[/dim]")

    console.print()
    console.print("[bold]Quick Start:[/bold]")
    console.print("  foundry doctor          Check setup and dependencies")
    console.print("  foundry config envs     List available environments")
    console.print("  foundry infra plan      Generate infrastructure configs")
    console.print("  foundry infra apply     Apply infrastructure changes")
    console.print()
    console.print("[bold]Environment Variables:[/bold]")
    console.print("  INFRAFOUNDRY_CONFIG_REPO    Path to configuration repository")
    console.print("  INFRAFOUNDRY_OUTPUT_DIR     Generated files root (default: ./generated)")
    console.print("  INFRAFOUNDRY_STRICT_MODE    Fail on missing secrets/snippets")
    console.print()
    console.print("Run [cyan]foundry --help[/cyan] for all commands")
    console.print()


# Subcommand contexts inherit help_option_names, so -h works on every command (#822).
@click.group(invoke_without_command=True, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(version="0.1.0", prog_name="foundry")
@click.option(
    "--debug",
    is_flag=True,
    default=False,
    help="Enable debug mode (show full tracebacks on errors)",
)
@click.option(
    "--config-dir",
    "-c",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    help="Path to configuration repository (overrides INFRAFOUNDRY_CONFIG_REPO)",
)
@click.option(
    "--strict-mode/--no-strict-mode",
    default=None,
    help="Enable strict mode (fail on missing secrets/snippets). Env: INFRAFOUNDRY_STRICT_MODE",
)
@click.option(
    "--fail-on-missing-secrets/--allow-missing-secrets",
    default=None,
    help="Fail when secrets files are missing. Env: INFRAFOUNDRY_FAIL_ON_MISSING_SECRETS",
)
@click.option(
    "--fail-on-missing-snippets/--allow-missing-snippets",
    default=None,
    help="Fail when cloud-init snippets are missing. Env: INFRAFOUNDRY_FAIL_ON_MISSING_SNIPPETS",
)
@click.pass_context
def foundry(
    ctx: click.Context,
    debug: bool,
    config_dir: Path | None,
    strict_mode: bool | None,
    fail_on_missing_secrets: bool | None,
    fail_on_missing_snippets: bool | None,
) -> None:
    """InfraFoundry - Infrastructure automation framework."""
    ctx.ensure_object(dict)

    # Enable debug mode if requested
    if debug:
        os.environ["INFRAFOUNDRY_LOG_LEVEL"] = "DEBUG"
    ctx.obj["debug"] = debug

    # Use --config-dir flag if provided, otherwise check environment variable
    # Made absolute once, so scripts and hooks that change directory still find it (#2098)
    if config_dir:
        ctx.obj["config_dir"] = absolute_path(config_dir)
    elif config_repo := os.getenv("INFRAFOUNDRY_CONFIG_REPO"):
        resolved_repo = absolute_path(config_repo)
        if str(resolved_repo) != config_repo:
            os.environ["INFRAFOUNDRY_CONFIG_REPO"] = str(resolved_repo)
        ctx.obj["config_dir"] = resolved_repo
    else:
        ctx.obj["config_dir"] = None

    # Read the config repository's infrafoundry.env before any manager is created
    config_env_dir = ctx.obj["config_dir"]
    ctx.obj["config_env"] = load_config_env(Path(config_env_dir)) if config_env_dir else None
    ctx.obj["age_key_default"] = (
        apply_age_key_default(Path(config_env_dir)) if config_env_dir else None
    )

    strict_config = _build_strict_config(
        strict_mode,
        fail_on_missing_secrets,
        fail_on_missing_snippets,
    )
    ctx.obj["strict_config"] = strict_config

    # Show welcome message when no subcommand is invoked
    if ctx.invoked_subcommand is None:
        _show_welcome(ctx)


# Import and register command groups
from infrafoundry.cli.commands.certs import certs
from infrafoundry.cli.commands.completion import completion
from infrafoundry.cli.commands.config import config
from infrafoundry.cli.commands.deps import deps
from infrafoundry.cli.commands.doctor import doctor
from infrafoundry.cli.commands.health import health
from infrafoundry.cli.commands.infra import infra
from infrafoundry.cli.commands.policy import policy
from infrafoundry.cli.commands.provider import provider
from infrafoundry.cli.commands.secrets import secrets
from infrafoundry.cli.commands.state import state

foundry.add_command(completion)
foundry.add_command(doctor)
foundry.add_command(infra)
foundry.add_command(config)
foundry.add_command(state)
foundry.add_command(secrets)
foundry.add_command(policy)
foundry.add_command(provider)
foundry.add_command(deps)
foundry.add_command(certs)
foundry.add_command(health)

# Alias for backwards compatibility during development
main = foundry

if __name__ == "__main__":
    foundry()
