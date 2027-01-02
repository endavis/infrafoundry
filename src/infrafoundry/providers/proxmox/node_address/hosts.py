"""Find and change a node's own line in a hosts file (#2188).

Pure text handling. Lines are split on ``\\n`` only, text after ``#`` is ignored, names are
compared without case, and only the address token of the node's line is ever replaced.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass


@dataclass(frozen=True)
class OwnLine:
    """The line that names the node."""

    index: int
    address: str


def own_line(text: str, node: str, fqdn: str) -> OwnLine:
    """Return the one line that names *node* and *fqdn*.

    Args:
        text: Content of the hosts file.
        node: Node name.
        fqdn: Fully qualified name of the node.

    Raises:
        ValueError: If no line or several lines name the node or its fqdn, if the line lacks
            one of the two names, or if its address is not a usable IPv4 address.
    """
    names = {node.casefold(), fqdn.casefold()}
    found: list[tuple[int, str, set[str]]] = []
    for index, line in enumerate(text.split("\n")):
        tokens = line.split("#", 1)[0].split()
        listed = {name.casefold() for name in tokens[1:]}
        if listed & names:
            found.append((index, tokens[0], listed))
    if not found:
        raise ValueError(f"no line of /etc/hosts names {node} or {fqdn}")
    if len(found) > 1:
        numbers = ", ".join(str(index + 1) for index, _, _ in found)
        raise ValueError(f"several lines of /etc/hosts name {node} or {fqdn}: lines {numbers}")
    index, address, listed = found[0]
    if missing := [name for name in (node, fqdn) if name.casefold() not in listed]:
        raise ValueError(f"the node's line in /etc/hosts lacks {', '.join(missing)}")
    try:
        parsed = ipaddress.IPv4Address(address)
    except ValueError:
        raise ValueError(
            f"the node's line in /etc/hosts has no IPv4 address: {address!r}"
        ) from None
    if parsed.is_loopback:
        raise ValueError(f"the node's line in /etc/hosts has the loopback address {address}")
    return OwnLine(index, address)


def replace_address(text: str, node: str, fqdn: str, address: str) -> str:
    """Return *text* with the address of the node's line replaced, all else unchanged.

    Args:
        text: Content of the hosts file.
        node: Node name.
        fqdn: Fully qualified name of the node.
        address: The new address.

    Raises:
        ValueError: As for :func:`own_line`.
    """
    found = own_line(text, node, fqdn)
    lines = text.split("\n")
    line = lines[found.index]
    start = line.index(found.address)
    lines[found.index] = line[:start] + address + line[start + len(found.address) :]
    return "\n".join(lines)
