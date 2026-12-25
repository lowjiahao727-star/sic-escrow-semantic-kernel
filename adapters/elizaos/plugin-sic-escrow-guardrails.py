"""ElizaOS thin adapter: 15 SIC Actions guarded by sic_guardrails.

Every Action calls guard_tool_call(role, tool, args) BEFORE forwarding to
`npx -y sic-escrow-mcp@0.1.0`. No framework dependency inside sic_guardrails.
"""
from __future__ import annotations

import json
from typing import Any

from sic_guardrails import (
    ALL_TOOLS,
    GuardError,
    GuardPolicy,
    guard_tool_call,
)
from sic_guardrails.security import assert_rpc_allowed

MCP_CMD = ["npx", "-y", "sic-escrow-mcp@0.1.0"]


def build_actions(
    policy: GuardPolicy | None = None,
    role: str = "poster",
    rpc_url: str = "http://127.0.0.1:18545",
    mainnet_authorized: bool = False,
):
    """Return one ElizaOS Action dict per SIC tool (15 total), all fail-closed.

    Enforces: read-only default, mainnet gate, and per-tx spend cap via the
    framework-agnostic budget ledger.
    """
    pol = policy or GuardPolicy(allow_writes=False, has_key=False,
                                mainnet_authorized=mainnet_authorized)
    assert_rpc_allowed(rpc_url)
    actions = []
    for tool in sorted(ALL_TOOLS):
        def handler(args: dict[str, Any], _tool: str = tool) -> dict[str, Any]:
            try:
                assert_rpc_allowed(rpc_url)
                guard_tool_call(role, _tool, args, policy=pol)
            except (GuardError, ValueError, RuntimeError) as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "forward": MCP_CMD, "tool": _tool, "args": dict(args)}
        actions.append({"name": tool, "description": f"Guarded SIC tool {tool}",
                        "handler": handler})
    return actions


if __name__ == "__main__":
    print(json.dumps({"actions": len(build_actions())}))
