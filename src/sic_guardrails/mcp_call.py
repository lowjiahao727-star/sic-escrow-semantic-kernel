"""One-shot MCP stdio call to `npx -y sic-escrow-mcp@0.1.0` for thin adapters.

Adapters must actually execute the tool (not just describe forwarding): the
parsed JSON dict is handed to ``run_guarded`` so the budget reservation is
committed only on a verified receipt.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
from typing import Any

MCP_CMD = "npx"
MCP_ARGS = ["-y", "sic-escrow-mcp@0.1.0"]


def _build_env(*, rpc_url: str, escrow: str | None, usdc: str | None,
               private_key: str | None, allow_writes: bool) -> dict[str, str]:
    env = dict(os.environ)
    env["SIC_RPC_URL"] = rpc_url
    if escrow:
        env["SIC_ESCROW_ADDRESS"] = escrow
    if usdc:
        env["SIC_USDC_ADDRESS"] = usdc
    if private_key:
        env["SIC_PRIVATE_KEY"] = private_key
    env["SIC_MCP_ALLOW_WRITES"] = "true" if allow_writes else "false"
    return env


async def _call_async(tool: str, args: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import TextContent

    params = StdioServerParameters(command=MCP_CMD, args=MCP_ARGS, env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        res = await session.call_tool(tool, args)
        text = ""
        for item in getattr(res, "content", None) or []:
            if isinstance(item, TextContent):
                text = item.text
                break
        if getattr(res, "isError", False):
            raise RuntimeError(f"MCP tool error: {text[:200]}")
        try:
            parsed = json.loads(text)
        except Exception as exc:
            raise RuntimeError(f"MCP non-JSON response: {text[:120]}") from exc
        if not isinstance(parsed, dict):
            raise TypeError("MCP response is not a JSON object")
        return parsed


def call_mcp_tool(tool: str, args: dict[str, Any], *, rpc_url: str,
                  escrow: str | None = None, usdc: str | None = None,
                  private_key: str | None = None,
                  allow_writes: bool = False) -> dict[str, Any]:
    """Synchronously call one SIC tool over real MCP stdio; returns the JSON dict."""
    env = _build_env(rpc_url=rpc_url, escrow=escrow, usdc=usdc,
                     private_key=private_key, allow_writes=allow_writes)
    coro = _call_async(tool, args, env)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(asyncio.run, coro).result()


def expected_for(tool: str, args: dict[str, Any] | None, rpc_url: str,
                 escrow: str | None) -> dict[str, Any]:
    """Build the run_guarded/verify_settlement expectation for a tool call."""
    from .events import WRITE_TOOL_EVENTS
    from .onchain import get_receipt

    exp: dict[str, Any] = {"rpc_url": rpc_url, "receipt_fetcher": get_receipt,
                           "escrow": escrow}
    sig = WRITE_TOOL_EVENTS.get(tool)
    if sig:
        exp["event"] = sig
        tid = (args or {}).get("taskId")
        if tid is not None:
            exp["task_id"] = tid
    return exp
