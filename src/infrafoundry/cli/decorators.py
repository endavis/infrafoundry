"""CLI decorators shared across commands."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from typing import Any

import click

from infrafoundry.core.exceptions import (
    ApplyDeclinedError,
    ConfigurationError,
    EnvironmentNotFoundError,
    InfraFoundryError,
    LockAcquisitionError,
    ProviderFilterError,
)

from .utils import console, raise_cli_error


def with_orchestrator(
    action: str,
    *,
    require_env: bool = True,
    load_credentials: bool = True,
    resolve_env: Callable[[dict[str, Any]], str | None] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Inject orchestrator + shared error handling into CLI commands.

    Args:
        action: Human-friendly description for error messages.
        require_env: Whether the command requires an --env option.
        load_credentials: Whether to load environment credentials automatically.
        resolve_env: Finds the environment from the command's arguments when it has no
            ``env`` option (a rollback reads it from the deployment). Used only then.
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(func)
        param_names = list(sig.parameters.keys())
        # Skip ctx + orchestrator when mapping args -> parameter names
        command_param_names = param_names[2:]

        @click.pass_context
        @wraps(func)
        def wrapper(ctx: click.Context, *args: Any, **kwargs: Any) -> Any:
            config_dir = (ctx.obj or {}).get("config_dir")

            bound_params: dict[str, Any] = {}
            for name, value in zip(command_param_names, args, strict=False):
                bound_params[name] = value
            bound_params.update(kwargs)

            env_name = bound_params.get("env")
            if require_env and not env_name:
                raise click.ClickException("Environment (--env) is required for this command.")

            try:
                if not env_name and resolve_env is not None:
                    env_name = resolve_env(bound_params)
                if load_credentials and env_name:
                    from .main import _load_env_credentials

                    _load_env_credentials(env_name, config_dir)

                from .main import _get_orchestrator

                orchestrator = _get_orchestrator(
                    config_dir,
                    (ctx.obj or {}).get("strict_config"),
                )
                return func(ctx, orchestrator, *args, **kwargs)
            except click.ClickException:
                # Already a Click exception, re-raise as-is
                raise
            except (KeyboardInterrupt, click.Abort) as exc:
                # User cancelled (Ctrl-C, or a prompt hit end of input).
                raise click.ClickException("Operation cancelled") from exc
            except (EnvironmentNotFoundError, ConfigurationError) as exc:
                # Configuration errors - show helpful message with error codes
                raise_cli_error(action, exc)
            except LockAcquisitionError as exc:
                # Lock contention - render actionable unlock instructions.
                msg = (
                    f"Environment '{exc.environment}' is locked by "
                    f"{exc.locked_by} since {exc.acquired_at} "
                    f"(expires {exc.expires_at}). Use 'foundry infra unlock "
                    f"--env {exc.environment}' to release."
                )
                raise click.ClickException(msg) from exc
            except ApplyDeclinedError as exc:
                # A no to the renewed question of an apply (#2083): the operator chose to
                # stop, so it ends like a no at the first question, with exit code 0. The
                # message names what was applied and what was not.
                console.warning(str(exc))
                return None
            except ProviderFilterError as exc:
                # Unknown --provider name - a usage mistake, not an unknown error.
                msg = (
                    f"Unknown provider(s): {', '.join(sorted(exc.requested))}. "
                    f"Available: {', '.join(sorted(exc.available))}"
                )
                raise click.ClickException(msg) from exc
            except InfraFoundryError as exc:
                # Other InfraFoundry errors - show with error codes
                raise_cli_error(action, exc)
            except Exception as exc:
                # All other exceptions - use error catalog
                raise_cli_error(action, exc)

        return wrapper

    return decorator
