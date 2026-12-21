"""HCL string helpers for the Tailscale templates.

The helpers live in :mod:`infrafoundry.core.hcl`, shared with the other providers; this
module keeps the import path the Tailscale and AWS providers use.
"""

from __future__ import annotations

from infrafoundry.core.hcl import hcl_list, hcl_string

__all__ = ["hcl_list", "hcl_string"]
