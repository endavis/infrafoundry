"""Edit one value of a YAML file in place, keeping comments, order and quoting.

PyYAML cannot round-trip comments, so the edit replaces only the characters of the target
value node (a *span edit*). Everything else stays byte-identical. After the edit the new text is
parsed and compared with the original document with just that one value set; any difference
(anchors, aliases, block-scalar edge cases) refuses the edit.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Sequence
from typing import Any

import yaml

from infrafoundry.core.config.yaml_loader import load_config_yaml
from infrafoundry.core.config_edit.errors import ConfigEditError

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def parse_key_path(path: str) -> list[str]:
    """Split a dotted key path into validated segments.

    Args:
        path: For example ``variables.admin_password`` or ``items.1.name``.

    Returns:
        The segments.

    Raises:
        ConfigEditError: If a segment is empty or holds anything but letters, digits, ``_``
            and ``-``.
    """
    segments = path.split(".")
    if not path or not all(_SEGMENT_RE.fullmatch(s) for s in segments):
        raise ConfigEditError(
            "a key path is dot-separated segments of letters, digits, '_' and '-'"
        )
    return segments


def parse_value(raw: str) -> Any:
    """Parse a command-line value as YAML, so ``3`` is an int and ``[a, b]`` a list.

    Args:
        raw: The value text.

    Returns:
        The parsed value.

    Raises:
        ConfigEditError: If the text is not valid YAML.
    """
    try:
        return load_config_yaml(raw)
    except yaml.YAMLError:
        raise ConfigEditError("the value is not valid YAML") from None


def _render_flow(value: Any) -> str:
    dumped = yaml.safe_dump(value, default_flow_style=True, width=float("inf"), allow_unicode=True)
    text = dumped.removesuffix("...\n").rstrip("\n")
    if "\n" in text:
        return json.dumps(value, ensure_ascii=False)
    return text


def _find_child(node: yaml.Node, segment: str) -> tuple[yaml.Node | None, yaml.Node | None]:
    """Return ``(key_node, value_node)``; ``key_node`` is None for a list item."""
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode) and key_node.value == segment:
                return key_node, value_node
    elif isinstance(node, yaml.SequenceNode) and segment.isdigit():
        index = int(segment)
        if index < len(node.value):
            return None, node.value[index]
    return None, None


def _set_path(data: Any, segments: Sequence[str], value: Any) -> None:
    """Set ``segments`` in parsed data the way the edit does (mapping keys match by text)."""
    for position, seg in enumerate(segments):
        last = position == len(segments) - 1
        if isinstance(data, dict):
            key = next((k for k in data if str(k) == seg), seg)
            if last:
                data[key] = value
                return
            data = data[key]
        elif isinstance(data, list):
            if last:
                data[int(seg)] = value
                return
            data = data[int(seg)]
        else:
            raise ConfigEditError("the key path does not match the document")


def set_yaml_text(text: str, segments: Sequence[str], value: Any) -> str:
    """Return ``text`` with the value at ``segments`` replaced (or a last key added).

    Args:
        text: The YAML file content.
        segments: Validated key path segments (see ``parse_key_path``).
        value: The new value, rendered in flow style.

    Returns:
        The new file content.

    Raises:
        ConfigEditError: If the path cannot be edited safely: a missing intermediate key, a
            flow-style or empty parent for a new key, a multi-document file, or any edit whose
            result differs from the expected document.
    """
    try:
        documents = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
        original = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ConfigEditError("the file is not valid YAML") from None
    if len(documents) != 1 or documents[0] is None:
        raise ConfigEditError("only a single-document, non-empty YAML file can be edited")
    if not segments:
        raise ConfigEditError("a key path is required")

    node: yaml.Node = documents[0]
    for seg in segments[:-1]:
        _key, child = _find_child(node, seg)
        if child is None:
            raise ConfigEditError(f"the key '{seg}' does not exist; only the last key is added")
        node = child
    last = segments[-1]
    _key, target = _find_child(node, last)
    rendered = _render_flow(value)

    if target is not None:
        start, end = target.start_mark.index, target.end_mark.index
        span = text[start:end]
        trailing = span[len(span.rstrip()) :]
        new_text = text[:start] + rendered + trailing + text[end:]
    else:
        new_text = _insert_key(text, node, last, rendered)

    expected = copy.deepcopy(original)
    _set_path(expected, segments, value)
    try:
        actual = yaml.safe_load(new_text)
    except yaml.YAMLError:
        raise ConfigEditError("the edit would produce invalid YAML; nothing was written") from None
    if actual != expected:
        raise ConfigEditError(
            "the edit would change more than the one value (anchors or aliases?); "
            "nothing was written"
        )
    return new_text


def _insert_key(text: str, parent: yaml.Node, key: str, rendered: str) -> str:
    if not isinstance(parent, yaml.MappingNode) or parent.flow_style or not parent.value:
        raise ConfigEditError(
            f"the key '{key}' does not exist and its parent is not a non-empty block mapping"
        )
    indent = parent.value[0][0].start_mark.column
    last_value = parent.value[-1][1]
    content_end = len(text[: last_value.end_mark.index].rstrip())
    newline = text.find("\n", content_end)
    line = " " * indent + f"{_render_flow(key)}: {rendered}"
    if newline == -1:
        return str(text.rstrip("\n") + "\n" + line + "\n")
    return str(text[: newline + 1] + line + "\n" + text[newline + 1 :])
