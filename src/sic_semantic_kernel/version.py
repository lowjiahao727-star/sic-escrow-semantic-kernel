"""Single source of truth for the pinned sic-escrow-mcp package version.

Both the RUNTIME client (npx args) and the SCHEMA test import this constant,
so they can never drift. Upgrading requires: change PINNED_MCP_VERSION here,
re-run tests/test_mcp_schema.py against the live server, and update README.
"""

PINNED_MCP_VERSION = "0.1.0"
MCP_PACKAGE = "sic-escrow-mcp"

# Exactly what the runtime subprocess launches.
MCP_NPX_ARGS = ["-y", f"{MCP_PACKAGE}@{PINNED_MCP_VERSION}"]

# Tested upstream revision used by the local deploy flow.
TESTED_SIC_COMMIT = "834b12def092c0008672f57defca35391e0a1e04"
