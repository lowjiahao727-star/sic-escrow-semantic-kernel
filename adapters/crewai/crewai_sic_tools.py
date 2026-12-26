"""CrewAI thin adapter: 15 SIC tools guarded by sic_guardrails.guard_tool_call.

Exposes `build_crewai_tools()` returning plain callables compatible with
CrewAI's `@tool` / tool-declaration contract; every call checks role matrix,
budget cap and mainnet gate before forwarding to `npx -y sic-escrow-mcp@0.1.0`.
"""
from __future__ import annotations

from typing import Any

from sic_guardrails import ALL_TOOLS, GuardError, GuardPolicy, run_guarded
from sic_guardrails.security import assert_rpc_allowed

MCP_CMD = ["npx", "-y", "sic-escrow-mcp@0.1.0"]


def build_crewai_tools(policy: GuardPolicy | None = None, role: str = "poster",
                       rpc_url: str = "http://127.0.0.1:18545") -> list[dict[str, Any]]:
    """Return 15 CrewAI tool descriptors, all fail closed by default."""
    pol = policy or GuardPolicy()
    assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)

    def make(tool: str):
        def run(**kwargs: Any) -> dict[str, Any]:
            try:
                assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)
                # Descriptor only: no broadcast happened, so release (no leak).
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
