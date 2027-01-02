"""Pure functions over the text of ``corosync.conf`` (no I/O).

The file is parsed into an order-preserving tree so that comments, unknown keys and unknown
sections round-trip unchanged. ``add_links`` and ``remove_link`` are the editing entry points;
a re-address is a removal followed by an addition.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

_SECTION_RE = re.compile(r"^(\S+)\s*\{$")
_RING_RE = re.compile(r"^ring(\d+)_addr$")
_INDENT = "  "


class CorosyncConfError(ValueError):
    """The text is not a corosync.conf this module can parse."""


class CorosyncChangeRefused(ValueError):  # noqa: N818  # named for what the caller refuses
    """The requested change would alter or remove something that exists."""


@dataclass
class Pair:
    """A ``key: value`` line."""

    key: str
    value: str


@dataclass
class Comment:
    """A ``# ...`` line."""

    text: str


@dataclass
class Blank:
    """An empty line."""


@dataclass
class Section:
    """A ``name { ... }`` block; the root has an empty name."""

    name: str
    items: list[Item] = field(default_factory=list)

    def sections(self, name: str) -> list[Section]:
        """Return the direct child sections called *name*."""
        return [i for i in self.items if isinstance(i, Section) and i.name == name]

    def get(self, key: str) -> str | None:
        """Return the value of the first direct pair called *key*."""
        for item in self.items:
            if isinstance(item, Pair) and item.key == key:
                return item.value
        return None


Item = Pair | Comment | Blank | Section


def parse(text: str) -> Section:
    """Parse corosync.conf text.

    Raises:
        CorosyncConfError: On unbalanced braces or a line that is not ``key: value``.
    """
    root = Section("")
    stack = [root]
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            stack[-1].items.append(Blank())
        elif line.startswith("#"):
            stack[-1].items.append(Comment(line))
        elif line == "}":
            if len(stack) == 1:
                raise CorosyncConfError(f"line {number}: unbalanced '}}'")
            stack.pop()
        elif match := _SECTION_RE.match(line):
            section = Section(match.group(1))
            stack[-1].items.append(section)
            stack.append(section)
        elif ":" in line:
            key, _, value = line.partition(":")
            stack[-1].items.append(Pair(key.strip(), value.strip()))
        else:
            raise CorosyncConfError(f"line {number}: expected 'key: value', got a line without ':'")
    if len(stack) != 1:
        raise CorosyncConfError(f"unbalanced braces: section '{stack[-1].name}' is not closed")
    return root


def _lines(section: Section, depth: int) -> list[str]:
    pad = _INDENT * depth
    out: list[str] = []
    for item in section.items:
        if isinstance(item, Pair):
            out.append(f"{pad}{item.key}: {item.value}")
        elif isinstance(item, Comment):
            out.append(f"{pad}{item.text}")
        elif isinstance(item, Blank):
            out.append("")
        else:
            out.append(f"{pad}{item.name} {{")
            out.extend(_lines(item, depth + 1))
            out.append(f"{pad}}}")
    return out


def serialize(root: Section) -> str:
    """Render the tree in Proxmox's layout (two-space indent, trailing newline)."""
    lines = _lines(root, 0)
    return "\n".join(lines) + "\n" if lines else ""


def _totem(root: Section) -> Section:
    totems = root.sections("totem")
    if not totems:
        raise CorosyncConfError("no totem section")
    return totems[0]


def config_version(root: Section) -> int:
    """Return ``totem.config_version``.

    Raises:
        CorosyncConfError: If it is missing or not an integer.
    """
    value = _totem(root).get("config_version")
    if value is None or not value.isdigit():
        raise CorosyncConfError("totem.config_version is missing or not an integer")
    return int(value)


def _interface_number(interface: Section) -> int:
    value = interface.get("linknumber")
    return int(value) if value is not None and value.isdigit() else 0


def interface_numbers(root: Section) -> list[int]:
    """Return the link number of every interface block, in file order."""
    return [_interface_number(i) for i in _totem(root).sections("interface")]


def link_numbers(root: Section) -> set[int]:
    """Return the configured link numbers.

    A link exists when it has an interface block or a ``ringN_addr``; link 0 is implicit when
    there is neither.
    """
    rings = {link for per_node in node_addresses(root).values() for link in per_node}
    return rings.union(interface_numbers(root)) or {0}


def node_addresses(root: Section) -> dict[str, dict[int, str]]:
    """Return ``{node name: {link: address}}`` from the nodelist."""
    result: dict[str, dict[int, str]] = {}
    for nodelist in root.sections("nodelist"):
        for node in nodelist.sections("node"):
            name = node.get("name")
            if name is None:
                continue
            addresses: dict[int, str] = {}
            for item in node.items:
                if isinstance(item, Pair) and (match := _RING_RE.match(item.key)):
                    addresses[int(match.group(1))] = item.value
            result[name] = addresses
    return result


def _raise_version(totem: Section, version: int) -> None:
    for item in totem.items:
        if isinstance(item, Pair) and item.key == "config_version":
            item.value = str(version + 1)
            break


def remove_link(text: str, link: int) -> tuple[str, Section | None]:
    """Remove a link: every ``ringN_addr`` of it and its interface block.

    Args:
        text: The current corosync.conf.
        link: The link number.

    Returns:
        The new text, with ``totem.config_version`` raised by one, and the removed interface
        block (None when the file had none).

    Raises:
        CorosyncChangeRefused: If the link does not exist, is the only one, or has a block
            that cannot safely be put back.
        CorosyncConfError: If *text* cannot be parsed.
    """
    root = parse(text)
    totem = _totem(root)
    version = config_version(root)
    links = link_numbers(root)
    if link not in links:
        raise CorosyncChangeRefused(f"link {link} is not in corosync.conf")
    if links == {link}:
        raise CorosyncChangeRefused(f"link {link} is the only link of the cluster")
    blocks = [i for i in totem.sections("interface") if _interface_number(i) == link]
    if len(blocks) > 1:
        raise CorosyncChangeRefused(f"link {link} has {len(blocks)} interface blocks")
    block = blocks[0] if blocks else None
    if block is not None:
        for key in ("bindnetaddr", "ringnumber"):
            if block.get(key) is not None:
                raise CorosyncChangeRefused(
                    f"the interface block of link {link} has '{key}', which may tie it to the "
                    "old network; remove that key first"
                )
        totem.items = [item for item in totem.items if item is not block]
    ring = f"ring{link}_addr"
    for nodelist in root.sections("nodelist"):
        for node in nodelist.sections("node"):
            node.items = [i for i in node.items if not (isinstance(i, Pair) and i.key == ring)]
    _raise_version(totem, version)
    return serialize(root), block


def _insert_ring(node: Section, link: int, address: str) -> None:
    ring_positions = [
        (index, int(match.group(1)))
        for index, item in enumerate(node.items)
        if isinstance(item, Pair) and (match := _RING_RE.match(item.key))
    ]
    lower = [index for index, number in ring_positions if number < link]
    if lower:
        position = max(lower) + 1
    elif ring_positions:
        position = min(index for index, _ in ring_positions)
    else:
        pairs = [i for i, item in enumerate(node.items) if isinstance(item, Pair)]
        position = (max(pairs) + 1) if pairs else len(node.items)
    node.items.insert(position, Pair(f"ring{link}_addr", address))


def add_links(
    text: str,
    links: Mapping[int, int | None],
    addresses: Mapping[str, Mapping[int, str]],
    blocks: Mapping[int, Section] | None = None,
) -> str:
    """Add missing links and node addresses; never change or remove what exists.

    Args:
        text: The current corosync.conf.
        links: Declared links, ``{link number: knet_link_priority or None}``.
        addresses: Declared addresses, ``{node: {link: address}}``.
        blocks: Interface blocks to insert for missing links instead of new ones.

    Returns:
        The new text, with ``totem.config_version`` raised by one, or *text* unchanged when
        there is nothing to add.

    Raises:
        CorosyncChangeRefused: On a different address for an existing one, or an address for a
            node that is not in the nodelist.
        CorosyncConfError: If *text* cannot be parsed.
    """
    root = parse(text)
    totem = _totem(root)
    version = config_version(root)
    existing_links = link_numbers(root)
    nodes = {
        n.get("name"): n
        for nl in root.sections("nodelist")
        for n in nl.sections("node")
        if n.get("name")
    }

    changed = False
    for name, per_link in addresses.items():
        node = nodes.get(name)
        if node is None:
            raise CorosyncChangeRefused(f"node '{name}' is not in the corosync nodelist")
        current = node_addresses(root)[name]
        for link in sorted(per_link):
            address = per_link[link]
            if link in current:
                if current[link] != address:
                    raise CorosyncChangeRefused(
                        f"node '{name}' link {link} has address {current[link]}, "
                        f"refusing to change it to {address}"
                    )
                continue
            _insert_ring(node, link, address)
            current[link] = address
            changed = True

    for link in sorted(links):
        if link in existing_links:
            continue
        block = (blocks or {}).get(link)
        if block is None:
            block = Section("interface", [Pair("linknumber", str(link))])
            priority = links[link]
            if priority is not None:
                block.items.append(Pair("knet_link_priority", str(priority)))
        interface_positions = [
            i
            for i, item in enumerate(totem.items)
            if isinstance(item, Section) and item.name == "interface"
        ]
        if interface_positions:
            position = max(interface_positions) + 1
        else:
            pair_positions = [i for i, item in enumerate(totem.items) if isinstance(item, Pair)]
            position = (max(pair_positions) + 1) if pair_positions else len(totem.items)
        totem.items.insert(position, block)
        changed = True

    if not changed:
        return text
    _raise_version(totem, version)
    return serialize(root)
