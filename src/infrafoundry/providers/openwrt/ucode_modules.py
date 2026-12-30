"""The ucode modules the ``community.openwrt`` modules and the handover script import (#2143).

One read-only shell fragment asks the device which of ``fs``, ``uci`` and ``ubus`` load, and
whether ``opkg`` exists. ``install_packages`` installs the missing ``ucode-mod-*`` packages
from the device's own feeds, only when the caller was allowed to (ADR-0062). Nothing is
upgraded, removed or forced: ``opkg install --nodeps`` of a fixed list of names.

The module does not import the validator, which imports this module.
"""

from __future__ import annotations

from dataclasses import dataclass

from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.providers.openwrt.glinet.tailscale import SshTransport

MODULES = ("fs", "uci", "ubus")
"""The modules a run needs, in a fixed order."""

PACKAGES = tuple(f"ucode-mod-{name}" for name in MODULES)
"""The only packages this module ever installs."""

PROBED = "INFRAFOUNDRY_UCODE_PROBED"
MISSING_PREFIX = "INFRAFOUNDRY_UCODE_MISSING:"
OPKG = "INFRAFOUNDRY_OPKG"

MODULE_PROBE = (
    'if ucode -e "0;" </dev/null >/dev/null 2>&1; then '
    f"echo {PROBED}; "
    f"for m in {' '.join(MODULES)}; do "
    "ucode -e \"import * as x from '$m';\" </dev/null >/dev/null 2>&1 "
    f'|| echo "{MISSING_PREFIX}$m"; '
    "done; fi; "
    f"if command -v opkg >/dev/null 2>&1; then echo {OPKG}; fi; true"
)
"""Read-only; always exits 0. Prints a marker per module that does not load."""

INSTALL_TIMEOUT = 180.0
"""Seconds for ``opkg update`` and ``opkg install``."""

_TAIL = 400


class UcodeModulesError(InfraFoundryError):
    """The ucode modules could not be checked or installed."""


@dataclass(frozen=True)
class ModuleState:
    """What the probe found on a device whose ``ucode`` runs."""

    missing: tuple[str, ...]
    """Packages of the modules that do not load, in the fixed order."""
    has_opkg: bool


def parse_modules(stdout: str) -> ModuleState | None:
    """Read the probe's output.

    Returns:
        The state, or ``None`` when ``ucode`` did not run (nothing to report).
    """
    lines = {line.strip() for line in stdout.splitlines()}
    if PROBED not in lines:
        return None
    missing = tuple(f"ucode-mod-{name}" for name in MODULES if f"{MISSING_PREFIX}{name}" in lines)
    return ModuleState(missing=missing, has_opkg=OPKG in lines)


def probe_modules(ssh: SshTransport) -> ModuleState | None:
    """Run the probe; ``None`` when it is inconclusive (no ucode, or no ssh session)."""
    done = ssh.run(MODULE_PROBE)
    if done.returncode != 0:
        return None
    return parse_modules(done.stdout)


def _tail(text: str) -> str:
    return text.strip()[-_TAIL:]


def _installed_names(listing: str) -> set[str]:
    return {line.split(" - ", 1)[0].strip() for line in listing.splitlines() if " - " in line}


def install_packages(ssh: SshTransport, packages: list[str]) -> None:
    """Install the missing ucode module packages and check that the modules now load.

    Args:
        ssh: Transport to the device.
        packages: Names from :data:`PACKAGES`.

    Raises:
        UcodeModulesError: If a name is outside the fixed list, a package is installed but its
            module does not load, an ``opkg`` step fails, or a module still does not load.
    """
    unknown = [p for p in packages if p not in PACKAGES]
    if unknown:
        raise UcodeModulesError(f"refusing to install packages outside the list: {unknown}")
    wanted = [p for p in PACKAGES if p in packages]
    if not wanted:
        return
    listed = ssh.run("opkg list-installed", timeout=60.0)
    if listed.returncode != 0:
        raise UcodeModulesError(
            f"opkg list-installed exited {listed.returncode}: {_tail(listed.stderr)}"
        )
    broken = [p for p in wanted if p in _installed_names(listed.stdout)]
    if broken:
        raise UcodeModulesError(
            f"{', '.join(broken)} is installed but the module does not load; "
            "fix it on the device, an install could upgrade it"
        )
    updated = ssh.run("opkg update", timeout=INSTALL_TIMEOUT)
    if updated.returncode != 0:
        raise UcodeModulesError(
            f"opkg update exited {updated.returncode}: {_tail(updated.stderr or updated.stdout)}"
        )
    done = ssh.run(f"opkg install --nodeps {' '.join(wanted)}", timeout=INSTALL_TIMEOUT)
    if done.returncode == 255:
        raise UcodeModulesError(
            "the opkg install did not finish and its result is unknown; run the command again"
        )
    if done.returncode != 0:
        raise UcodeModulesError(
            f"opkg install exited {done.returncode}: {_tail(done.stderr or done.stdout)}"
        )
    state = probe_modules(ssh)
    if state is None:
        raise UcodeModulesError("the modules could not be checked after the install")
    if state.missing:
        raise UcodeModulesError(f"{', '.join(state.missing)} still does not load after the install")
