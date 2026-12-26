"""Guarded MCP stdio proxy: every tool call goes through guard_tool_call first.

Usage: python3 -m sic_guardrails_mcp [--role poster|worker|arbiter|observer]
                                     [--allow-writes] [--rpc-url URL]
Launches official `npx -y sic-escrow-mcp@0.1.0` as a child MCP stdio server,
mirrors tools/list (15 tools) and filters tools/call through run_guarded
(guard -> forward -> commit/release/uncertain). Fail-closed by default
(read-only, no key). The upstream child session is created once and reused.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os

from mcp import StdioServerParameters
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

from sic_guardrails import ALL_TOOLS, BudgetLedger, GuardError, GuardPolicy, run_guarded
from sic_guardrails.security import assert_rpc_allowed
from sic_guardrails.tools_helpers import usdc_to_base

from .upstream import UpstreamSession

MCP_CMD = os.getenv("SIC_GUARDRAILS_UPSTREAM_CMD", "npx")
MCP_ARGS = os.getenv("SIC_GUARDRAILS_UPSTREAM_ARGS", "-y sic-escrow-mcp@0.1.0").split()


def _blocked(msg: str, *, is_error: bool = True) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(
        {"blocked_by_guard" if is_error else "error": msg}))], isError=is_error)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="observer")
    ap.add_argument("--allow-writes", action="store_true")
    ap.add_argument("--rpc-url", default=os.getenv("SIC_RPC_URL", "http://127.0.0.1:18545"))
    a = ap.parse_args()
    mainnet_ok = os.getenv("SIC_MAINNET", "").strip().lower() in {"1", "true", "yes"}
    assert_rpc_allowed(a.rpc_url, mainnet_authorized=mainnet_ok)
    budget = None
    max_usdc = os.getenv("SIC_MCP_MAX_TASK_USDC")
    if max_usdc:
        limit = usdc_to_base(max_usdc)
        budget = BudgetLedger(max_per_tx_base=limit, max_cumulative_base=limit)
    policy = GuardPolicy(allow_writes=a.allow_writes,
                         has_key=bool(os.getenv("SIC_PRIVATE_KEY")),
                         mainnet_authorized=mainnet_ok,
                         rpc_url=a.rpc_url,
                         budget=budget)
    child_env = {**os.environ, "SIC_RPC_URL": a.rpc_url,
                 # The child write switch always mirrors the CLI flag; never
                 # trust an inherited SIC_MCP_ALLOW_WRITES value.
                 "SIC_MCP_ALLOW_WRITES": "true" if a.allow_writes else "false"}
    params = StdioServerParameters(command=MCP_CMD, args=MCP_ARGS, env=child_env)
    upstream = UpstreamSession(params)
    server = Server("sic-guardrails-mcp")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        items = (await upstream.request(lambda s: s.list_tools())).tools
        return [Tool(name=t.name, description=t.description or "", inputSchema=t.inputSchema)
                for t in items if t.name in ALL_TOOLS]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        try:
            assert_rpc_allowed(a.rpc_url, mainnet_authorized=mainnet_ok)
        except (GuardError, ValueError, RuntimeError) as exc:
            return _blocked(f"{type(exc).__name__}: {exc}")

        def forward():
            async def _call():
                res = await upstream.request(lambda s: s.call_tool(name, arguments))
                text = res.content[0].text if getattr(res, "content", None) else ""
                if getattr(res, "isError", False):
                    raise RuntimeError(f"MCP isError: {text[:200]}")
                try:
                    parsed = json.loads(text)
                except Exception as exc:
                    raise RuntimeError(f"MCP non-JSON response: {text[:120]}") from exc
                if not isinstance(parsed, dict):
                    raise TypeError("MCP response is not a JSON object")
                return parsed
            return _call()

        try:
            result = await run_guarded(a.role, name, arguments, forward, policy)
        except (GuardError, ValueError, RuntimeError) as exc:
            return _blocked(f"{type(exc).__name__}: {exc}")
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result))],
            isError=False)

    async def run() -> None:
        try:
            async with stdio_server() as (r, w):
                await server.run(r, w, server.create_initialization_options())
        finally:
            await upstream.close()

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
