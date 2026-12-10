"""Exceptions of the config-edit layer."""

from __future__ import annotations

from infrafoundry.core.exceptions import InfraFoundryError


class ConfigEditError(InfraFoundryError):
    """A config or secret edit was refused or failed. The message never carries a secret."""


class ConfigEditValidationError(ConfigEditError):
    """The edit made the environment invalid; the file was restored."""

    def __init__(self, message: str, errors: list[str]) -> None:
        """Initialize the error.

        Args:
            message: Human-readable summary.
            errors: The validation error messages.
        """
        super().__init__(message)
        self.errors = errors
