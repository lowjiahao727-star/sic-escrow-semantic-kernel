"""Protected Semantic Kernel tool registration (Round-2 P0).

The raw MCPStdioPlugin registers the 15 raw sic-escrow-mcp tools on the Kernel;
those call session.call_tool() directly and bypass role/key authorization.
This module fixes that by:

  1. Connecting the MCP client with load_tools=True (raw tools exist only on the private MCP plugin, never on the Agent Kernel) (no raw tools registered).
  2. Registering 15 PROTECTED kernel functions that route through SicTools.call
     (which enforces role/key/write checks before dispatch).
  3. Adding a FUNCTION_INVOCATION filter that re-authorizes every tool call,
     including agent auto-selected tools.
  4. Emitting secret-free audit events for every attempted call.
"""

from __future__ import annotations

import time
from typing import Any

from semantic_kernel import Kernel
from semantic_kernel.filters.filter_types import FilterTypes
from semantic_kernel.functions import kernel_function

from .client import SicMcpClient
from .roles import ALL_TOOLS_MAPPING, assert_role_key_binding
from .security import GuardError, redact
from .tools import SicTools


def _audit_event(role: str, tool: str, allowed: bool, reason: str = "") -> dict:
    """Secret-free audit record (no keys, no URLs, no tokens)."""
    return {
        "ts": time.time(),
        "role": role,
        "tool": tool,
        "allowed": allowed,
        "reason": redact(reason),
    }


class ProtectedKernelTools:
    """Registers only protected SIC wrappers on a fresh Kernel."""

    def __init__(self, client: SicMcpClient, tools: SicTools, kernel: Kernel | None = None) -> None:
        self.client = client
        self.tools = tools
        self.kernel = kernel or Kernel()
        self.events: list[dict] = []

    def _authorize(self, tool: str) -> None:
        # Use the SAME frozen config as the dispatch gate (client._mcp_checked).
        # Reading mutable public fields here would let a post-connect mutation
        # produce an authorization decision that dispatch later rejects.
        cfg = self.client._frozen
        if cfg is None:
            raise RuntimeError("not connected; authorization unavailable")
        assert_role_key_binding(
            cfg.role, tool,
            allow_writes=cfg.allow_writes,
            has_key=cfg.has_key,
        )

    def make_filter(self):
        """Function-invocation filter: re-authorize every kernel function call."""
        outer = self

        async def protected_filter(context, next=None, **kwargs):  # type: ignore[no-untyped-def]
            # SK 1.48 passes the continuation as keyword `next`.
            next_fn = next
            if next_fn is None:
                next_fn = kwargs.get("next_fn")
            fn = getattr(context, "function", None)
            name = getattr(fn, "name", "") if fn else ""
            if name in ALL_TOOLS_MAPPING:
                try:
                    outer._authorize(name)
                    outer.events.append(_audit_event(outer.client.role, name, True))
                except GuardError as exc:
                    outer.events.append(_audit_event(outer.client.role, name, False, str(exc)))
                    raise
            await next_fn(context)

        return protected_filter

    def _make_protected_function(self, tool_name: str, method_name: str):
        outer = self

        @kernel_function(name=tool_name, description=f"Protected SIC tool {tool_name}")
        async def protected(arguments: dict[str, Any] | None = None):
            # SK does not support **kwargs on kernel functions; arguments are
            # passed as a single dict. Authorize BEFORE any MCP dispatch.
            outer._authorize(tool_name)
            outer.events.append(_audit_event(outer.client.role, tool_name, True))
            result = await outer.tools.call(tool_name, **(arguments or {}))
            return result.raw

        protected.__name__ = method_name
        return protected

    def register(self) -> Kernel:
        """Attach the filter and register one protected function per SIC tool."""
        self.kernel.add_filter(FilterTypes.FUNCTION_INVOCATION, self.make_filter())
        for tool_name, method_name in ALL_TOOLS_MAPPING.items():
            self.kernel.add_function(
                plugin_name="SIC",
                function=self._make_protected_function(tool_name, method_name),
            )
        return self.kernel

    def audit_events(self) -> list[dict]:
        return list(self.events)
