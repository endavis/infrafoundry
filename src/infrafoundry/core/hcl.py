"""HCL string helpers shared by the providers that write YAML values into Terraform.

A value from YAML reaches Terraform as an HCL string literal. HCL differs from JSON in
two ways that matter here: it expands ``${...}`` and ``%{...}`` template sequences inside
a quoted string, and it has no ``\\b``, ``\\f`` or surrogate-pair escapes. The helpers
here escape both, so the value reaches Terraform exactly as written.
"""

from __future__ import annotations

from collections.abc import Iterable

_ESCAPES: dict[str, str] = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


def hcl_string(value: str) -> str:
    """Render ``value`` as a quoted HCL string literal with no interpolation.

    Args:
        value: The text to embed.

    Returns:
        A double-quoted literal. Quotes, backslashes and control characters are escaped
        with the sequences HCL knows (``\\n``, ``\\r``, ``\\t``, ``\\uXXXX``); other
        characters, non-ASCII included, are kept as written. ``${`` becomes ``$${`` and
        ``%{`` becomes ``%%{``, which makes HCL emit them literally.
    """
    out: list[str] = []
    for char in str(value):
        escaped = _ESCAPES.get(char)
        if escaped is not None:
            out.append(escaped)
        elif ord(char) < 0x20:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(char)
    return '"' + "".join(out).replace("${", "$${").replace("%{", "%%{") + '"'


def hcl_list(values: Iterable[str]) -> str:
    """Render strings as an HCL list literal.

    Args:
        values: The strings to embed, each escaped as by :func:`hcl_string`.

    Returns:
        ``[...]`` with the elements comma-separated on one line.
    """
    return "[" + ", ".join(hcl_string(v) for v in values) + "]"
