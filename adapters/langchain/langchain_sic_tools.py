"""LangChain thin adapter: 15 SIC tools guarded by sic_guardrails.

Every call really connects to `npx -y sic-escrow-mcp@0.1.0` over MCP stdio,
parses the tool's JSON result and hands the dict to run_guarded, so the budget
reservation is committed only on a verified 0x1 receipt (released only when
explicitly not broadcast, otherwise marked uncertain).
"""
from __future__ import annotations

import os
from dataclasses import replace
from typing import Any

from sic_guardrails import (
    ALL_TOOLS,
    SETTLEMENT_TOOLS,
    GuardError,
    GuardPolicy,
    run_guarded,
)
from sic_guardrails.mcp_call import call_mcp_tool, expected_for
from sic_guardrails.security import assert_rpc_allowed, redact

MCP_CMD = ["npx", "-y", "sic-escrow-mcp@0.1.0"]


def build_langchain_tools(policy: GuardPolicy | None = None, role: str = "poster",
                          rpc_url: str = "http://127.0.0.1:18545",
                          escrow: str | None = None, usdc: str | None = None,
                          private_key: str | None = None) -> list[dict[str, Any]]:
    """Return 15 LangChain-compatible tool descriptors; all fail closed."""
    pol = policy or GuardPolicy()
    assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)
    escrow_addr = escrow or os.getenv("SIC_ESCROW_ADDRESS")
    usdc_addr = usdc or os.getenv("SIC_USDC_ADDRESS")
    key = private_key or os.getenv("SIC_PRIVATE_KEY")

    def resolve_settlement_amount(_tool: str, args: dict[str, Any]) -> int:
        task_id = args.get("taskId")
        if task_id is None:
            raise ValueError("taskId required for settlement budget")
        data = call_mcp_tool(
            "sic_read_task", {"taskId": str(task_id)}, rpc_url=rpc_url,
            role=role, escrow=escrow_addr, usdc=usdc_addr, private_key=key,
            allow_writes=pol.allow_writes,
        )
        raw_amount = data.get("amount")
        if isinstance(raw_amount, bool) or not isinstance(raw_amount, (str, int)):
            raise ValueError("invalid settlement task amount type")
        amount = int(raw_amount)
        if amount <= 0 or amount > 2**96 - 1:
            raise ValueError("invalid settlement task amount range")
        return amount

    def make(tool: str):
        def run(**kwargs: Any) -> dict[str, Any]:
            try:
                assert_rpc_allowed(rpc_url, mainnet_authorized=pol.mainnet_authorized)
                call_policy = pol
                expected = expected_for(tool, kwargs, rpc_url, escrow_addr)
                if tool in SETTLEMENT_TOOLS and pol.budget is not None:
                    settlement_amount = resolve_settlement_amount(tool, kwargs)
                    call_policy = replace(
                        pol,
                        settlement_amount_resolver=lambda _tool, _args: settlement_amount,
                    )
                    expected["amount_base"] = settlement_amount
                result = run_guarded(
                    role, tool, kwargs,
                    lambda: call_mcp_tool(
                        tool, kwargs, rpc_url=rpc_url, role=role,
                        escrow=escrow_addr, usdc=usdc_addr, private_key=key,
                        allow_writes=pol.allow_writes),
                    call_policy, expected=expected)
            except (GuardError, ValueError, RuntimeError, TypeError) as exc:
                return {"ok": False, "error": redact(str(exc), secrets=(key,) if key else ())}
            if isinstance(result, dict):
                return {"ok": True, **result}
            return {"ok": True, "result": result}
        return run

    return [{"name": t, "description": f"Guarded SIC tool {t}", "func": make(t)}
            for t in sorted(ALL_TOOLS)]


def as_structured_tools(**kwargs: Any) -> list[Any]:
    """Convert descriptors to real `langchain_core.tools.StructuredTool` objects."""
    from langchain_core.tools import StructuredTool

    return [StructuredTool.from_function(func=d["func"], name=d["name"],
                                         description=d["description"])
            for d in build_langchain_tools(**kwargs)]
