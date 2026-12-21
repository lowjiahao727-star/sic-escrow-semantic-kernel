"""Semantic Kernel integration for SIC USDC task escrow.

Public API::

    from sic_semantic_kernel import SicSemanticKernelPlugin, hire_and_pay, redact

The plugin loads the published ``sic-escrow-mcp`` server over stdio and exposes
its 15 tools to Semantic Kernel agents. Safety is default-on: read-only unless
writes are enabled, live RPC refused without ``SIC_MAINNET=true``, per-instance
signer keys, and secret redaction on all tool output.

SIC is unaudited, AI-reviewed only and capped at 100 USDC/task, 1000 USDC total.
Never share a private key with anyone.
"""

from .agents import SicSemanticKernelPlugin, hire_and_pay
from .client import BASE_ESCROW, BASE_USDC, SicMcpClient
from .security import (
    ALL_TOOLS,
    READ_TOOLS,
    WRITE_TOOLS,
    GuardError,
    assert_rpc_allowed,
    assert_tool_allowed,
    build_env,
    is_local_rpc,
    redact,
)
from .tools import SicTools, call_tool, parse_json_tool, to_text
from .version import MCP_NPX_ARGS, MCP_PACKAGE, PINNED_MCP_VERSION, TESTED_SIC_COMMIT

__all__ = [
    "ALL_TOOLS",
    "BASE_ESCROW",
    "BASE_USDC",
    "MCP_NPX_ARGS",
    "MCP_PACKAGE",
    "PINNED_MCP_VERSION",
    "READ_TOOLS",
    "TESTED_SIC_COMMIT",
    "WRITE_TOOLS",
    "GuardError",
    "SicMcpClient",
    "SicSemanticKernelPlugin",
    "SicTools",
    "assert_rpc_allowed",
    "assert_tool_allowed",
    "build_env",
    "call_tool",
    "hire_and_pay",
    "is_local_rpc",
    "parse_json_tool",
    "redact",
    "to_text",
]
