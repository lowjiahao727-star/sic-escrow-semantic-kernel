"""ElizaOS thin adapter: 15 SIC Actions guarded by sic_guardrails.

Every Action really connects to `npx -y sic-escrow-mcp@0.1.0` over MCP stdio
and hands the parsed JSON dict to run_guarded for commit/release/uncertain
settlement of the budget reservation.
"""
from __future__ import annotations

import json
import os
from typing import Any

from sic_guardrails import (
    ALL_TOOLS,
    GuardError,
    GuardPolicy,
    run_guarded,
)
from sic_guardrails.mcp_call import call_mcp_tool, expected_for
from sic_guardrails.security import assert_rpc_allowed, redact

MCP_CMD = ["npx", "-y", "sic-escrow-mcp@0.1.0"]


def build_actions(
    policy: GuardPolicy | None = None,
    role: str = "poster",
    rpc_url: str = "http://127.0.0.1:18545",
    mainnet_authorized: bool = False,
    escrow: str | None = None,
    usdc: str | None = None,
    private_key: str | None = None,
):
    """Return one ElizaOS Action dict per SIC tool (15 total), all fail-closed.

    Enforces: read-only default, mainnet gate, and per-tx spend cap via the
    framework-agnostic budget ledger.
    """
    pol = policy or GuardPolicy(allow_writes=False, has_key=False,
                                mainnet_authorized=mainnet_authorized)
    assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)
    escrow_addr = escrow or os.getenv("SIC_ESCROW_ADDRESS")
    usdc_addr = usdc or os.getenv("SIC_USDC_ADDRESS")
    key = private_key or os.getenv("SIC_PRIVATE_KEY")
    actions = []
    for tool in sorted(ALL_TOOLS):
        def handler(args: dict[str, Any], _tool: str = tool) -> dict[str, Any]:
            try:
                assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)
                result = run_guarded(
                    role, _tool, args,
                    lambda: call_mcp_tool(
                        _tool, args, rpc_url=rpc_url, role=role,
                        escrow=escrow_addr, usdc=usdc_addr, private_key=key,
                        allow_writes=pol.allow_writes),
                    pol, expected=expected_for(_tool, args, rpc_url, escrow_addr))
            except (GuardError, ValueError, RuntimeError, TypeError) as exc:
                return {"ok": False, "error": redact(str(exc), secrets=(key,) if key else ())}
            if isinstance(result, dict):
                return {"ok": True, **result}
            return {"ok": True, "result": result}
        actions.append({"name": tool, "description": f"Guarded SIC tool {tool}",
                        "handler": handler})
    return actions


if __name__ == "__main__":
    print(json.dumps({"actions": len(build_actions())}))
