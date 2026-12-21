"""Shell helpers that find one ESXi VM by its exact name.

``vim-cmd vmsvc/getallvms`` prints a text table. A VM name can hold spaces and brackets and an
annotation can hold anything, line breaks included, so a row does not tell for certain where the
name ends or whose row it is. The remote script built here uses the table only to collect
candidate ids. It then reads the name and the .vmx path of each candidate from its own
``get.summary`` record, compares the name as a literal string, and acts only when exactly one VM
matches.
"""

import re
from collections.abc import Mapping

# The name reaches awk through the environment: ``awk -v`` would process escape sequences in it.
# Prints the id of each row whose text after the id starts with the name.
_CANDIDATES_AWK = r"""
BEGIN { name = ENVIRON["IF_VM_NAME"] }
/^[0-9]+ / {
  id = $1
  rest = $0
  sub(/^[0-9]+ +/, "", rest)
  if (substr(rest, 1, length(name) + 1) == name " ") print id
}
"""

# Reads one get.summary record. Prints the datastore and the .vmx path when the name is equal.
# The first name after "config =" is the VM name; the annotation comes later in the record.
_CONFIRM_AWK = r"""
BEGIN { name = ENVIRON["IF_VM_NAME"] }
/^ *config = / { in_config = 1 }
in_config && !named && /^ *name = "/ {
  value = $0
  sub(/^ *name = "/, "", value)
  sub(/",? *$/, "", value)
  gsub(/\\"/, "\"", value)
  if (value != name) exit
  named = 1
}
named && /^ *vmPathName = "\[/ {
  path = $0
  sub(/^ *vmPathName = "\[/, "", path)
  sub(/",? *$/, "", path)
  datastore = path
  sub(/\].*/, "", datastore)
  sub(/^[^]]*\] /, "", path)
  print datastore
  print path
  exit
}
"""

# Exit codes: 2 empty name, 3 no match, 4 more than one match, 5 the host or a VM is unreadable.
_SELECT = rf"""IFS= read -r IF_VM_NAME; export IF_VM_NAME
[ -n "$IF_VM_NAME" ] || {{ echo "VM name is empty" >&2; exit 2; }}
LIST=$(vim-cmd vmsvc/getallvms) || {{ echo "cannot list the VMs of the host" >&2; exit 5; }}
IDS=$(printf "%s\n" "$LIST" | awk '{_CANDIDATES_AWK}' | sort -u)
COUNT=0
for ID in $IDS; do
  SUMMARY=$(vim-cmd vmsvc/get.summary "$ID") || {{ echo "cannot read VM $ID" >&2; exit 5; }}
  FOUND=$(printf "%s\n" "$SUMMARY" | awk '{_CONFIRM_AWK}')
  [ -n "$FOUND" ] || continue
  COUNT=$((COUNT + 1))
  VMID=$ID
  DATASTORE=$(printf "%s\n" "$FOUND" | sed -n 1p)
  VMXPATH=$(printf "%s\n" "$FOUND" | sed -n 2p)
done
[ "$COUNT" -gt 0 ] || {{ echo "no VM named exactly that was found on the host" >&2; exit 3; }}
[ "$COUNT" -eq 1 ] || {{ echo "more than one VM has exactly that name" >&2; exit 4; }}
"""

_ACTIONS = {
    "power_on": 'vim-cmd vmsvc/power.on "$VMID"',
    "destroy": 'vim-cmd vmsvc/power.off "$VMID" 2>/dev/null; vim-cmd vmsvc/destroy "$VMID"',
}

_ETHERNET_NAME = re.compile(r"ethernet[0-9]+")
_MAC_ADDRESS = re.compile(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}")


def build_vm_script(action: str) -> str:
    """Build the remote shell script that acts on the one VM with the exact name.

    The script reads the VM name from the first line of its standard input. It exits non-zero
    without running ``action`` when no VM or more than one VM has exactly that name.

    Args:
        action: ``power_on`` or ``destroy``.

    Returns:
        Shell code for the ESXi host, free of ``${`` and ``%{`` so it can sit in a Terraform
        heredoc. Pass it through ``sq`` to put it in a single-quoted word.

    Raises:
        ValueError: If ``action`` is unknown.
    """
    if action not in _ACTIONS:
        raise ValueError(f"unknown VM action: {action}")
    return _SELECT + _ACTIONS[action]


def build_set_mac_script(mac_map: Mapping[str, str]) -> str:
    """Build the remote shell script that sets static MAC addresses in the VM's .vmx file.

    The VM is selected as in ``build_vm_script``. The file path stays in a variable of the remote
    script, so no part of it is read as shell code.

    Args:
        mac_map: MAC address per virtual network card, for example ``ethernet0``.

    Returns:
        Shell code for the ESXi host, with the same properties as ``build_vm_script``.

    Raises:
        ValueError: If a card name or a MAC address is malformed.
    """
    lines = [
        'FULL_PATH="/vmfs/volumes/$DATASTORE/$VMXPATH"',
        '[ -f "$FULL_PATH" ] || { echo "the .vmx file of the VM was not found" >&2; exit 5; }',
    ]
    for eth, mac in mac_map.items():
        if not _ETHERNET_NAME.fullmatch(eth) or not _MAC_ADDRESS.fullmatch(mac):
            raise ValueError(f"invalid mac_map entry: {eth!r}: {mac!r}")
        lines += [
            f"sed -i 's/{eth}.addressType = .*/{eth}.addressType = \"static\"/' "
            '"$FULL_PATH" || exit 1',
            f"sed -i '/{eth}.generatedAddress/d' \"$FULL_PATH\" || exit 1",
            f"if grep -q '{eth}.address ' \"$FULL_PATH\"; then",
            f'  sed -i \'s/{eth}.address = .*/{eth}.address = "{mac}"/\' "$FULL_PATH" || exit 1',
            "else",
            f'  echo \'{eth}.address = "{mac}"\' >> "$FULL_PATH" || exit 1',
            "fi",
        ]
    return _SELECT + "\n".join(lines)


def sq(script: str) -> str:
    """Escape text for the inside of a single-quoted shell word.

    Args:
        script: Shell code that may hold single quotes.

    Returns:
        The text with each single quote written as ``'\\''``.
    """
    return script.replace("'", "'\\''")
