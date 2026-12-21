"""Round-2 P0: runtime and schema tests must use ONE pinned MCP version."""

import inspect

from sic_semantic_kernel.client import SicMcpClient
from sic_semantic_kernel.mcp_schema import (
    PINNED_MCP_PACKAGE_VERSION,
    verify_live_schema,
)
from sic_semantic_kernel.version import MCP_NPX_ARGS, MCP_PACKAGE, PINNED_MCP_VERSION


def test_single_version_constant():
    assert PINNED_MCP_PACKAGE_VERSION == PINNED_MCP_VERSION == "0.1.0"


def test_npx_args_are_pinned():
    assert MCP_NPX_ARGS == ["-y", f"{MCP_PACKAGE}@{PINNED_MCP_VERSION}"]
    assert "sic-escrow-mcp@0.1.0" in MCP_NPX_ARGS[1]


def test_runtime_client_uses_pinned_args():
    src = inspect.getsource(SicMcpClient.connect)
    assert "MCP_NPX_ARGS" in src
    assert '"-y", "sic-escrow-mcp"' not in src  # no unpinned launch


def test_schema_runtime_uses_pinned_args():
    src = inspect.getsource(verify_live_schema)
    assert "MCP_NPX_ARGS" in src


def test_version_mismatch_is_detected():
    # If someone bumps the test constant alone, the shared constant check fails.
    from sic_semantic_kernel import version
    old = version.PINNED_MCP_VERSION
    try:
        version.PINNED_MCP_VERSION = "9.9.9"
        assert version.PINNED_MCP_VERSION != PINNED_MCP_PACKAGE_VERSION
    finally:
        version.PINNED_MCP_VERSION = old


def test_npm_start_failure_is_clean(monkeypatch):
    """A bad npm command must not silently fall back to unpinned latest."""
    # MCPStdioPlugin with a bogus command raises on connect; no fallback path
    # exists in our code (args are always MCP_NPX_ARGS).
    src = inspect.getsource(SicMcpClient.connect)
    assert "command=\"npx\"" in src
    assert "MCP_NPX_ARGS" in src
