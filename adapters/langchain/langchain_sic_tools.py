"""LangChain thin adapter: 15 SIC tools guarded by sic_guardrails.guard_tool_call.

Zero extra dependency: returns descriptors consumable by LangChain's
`StructuredTool.from_function(func=..., name=..., description=...)` (or
`Tool(...)`), plus a ready-to-use `as_structured_tools()` helper when
`langchain_core` is installed. Every call checks role matrix + budget ledger
+ mainnet gate before forwarding to `npx -y sic-escrow-mcp@0.1.0`.
"""
from __future__ import annotations

from typing import Any

from sic_guardrails import ALL_TOOLS, GuardError, GuardPolicy, run_guarded
from sic_guardrails.security import assert_rpc_allowed

MCP_CMD = ["npx", "-y", "sic-escrow-mcp@0.1.0"]


def build_langchain_tools(policy: GuardPolicy | None = None, role: str = "poster",
                          rpc_url: str = "http://127.0.0.1:18545") -> list[dict[str, Any]]:
    """Return 15 LangChain-compatible tool descriptors; all fail closed."""
    pol = policy or GuardPolicy()
    assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)

    def make(tool: str):
        def run(**kwargs: Any) -> dict[str, Any]:
            try:
                assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)
                # The adapter only produces a forwarding descriptor; nothing
                # is broadcast here, so the reservation is released (no leak).
                return run_guarded(
                    role, tool, kwargs,
                    lambda: {"ok": True, "forward": MCP_CMD, "tool": tool,
                             "args": kwargs, "not_broadcast": True},
                    pol)
            except (GuardError, ValueError, RuntimeError) as exc:
                return {"ok": False, "error": str(exc)}
        return run

    return [{"name": t, "description": f"Guarded SIC tool {t}", "func": make(t)}
            for t in sorted(ALL_TOOLS)]


def as_structured_tools(**kwargs: Any) -> list[Any]:
    """Convert descriptors to real `langchain_core.tools.StructuredTool` objects."""
    from langchain_core.tools import StructuredTool

    return [StructuredTool.from_function(func=d["func"], name=d["name"],
                                         description=d["description"])
            for d in build_langchain_tools(**kwargs)]
