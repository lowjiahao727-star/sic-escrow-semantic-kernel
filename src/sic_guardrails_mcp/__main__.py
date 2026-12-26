"""Guarded MCP stdio proxy: every tool call goes through guard_tool_call first.

Usage: python3 -m sic_guardrails_mcp [--role poster|worker|arbiter|observer]
                                     [--allow-writes] [--rpc-url URL]
Launches official `npx -y sic-escrow-mcp@0.1.0` as a child MCP stdio server,
mirrors tools/list (15 tools) and filters tools/call through guard_tool_call
before forwarding. Fail-closed by default (read-only, no key). The upstream
child session is created once and reused for every call.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os

from mcp import StdioServerParameters
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from sic_guardrails import ALL_TOOLS, GuardError, GuardPolicy, guard_tool_call
from sic_guardrails.security import assert_rpc_allowed

from .upstream import UpstreamSession

MCP_CMD = os.getenv("SIC_GUARDRAILS_UPSTREAM_CMD", "npx")
MCP_ARGS = os.getenv("SIC_GUARDRAILS_UPSTREAM_ARGS", "-y sic-escrow-mcp@0.1.0").split()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="observer")
    ap.add_argument("--allow-writes", action="store_true")
    ap.add_argument("--rpc-url", default=os.getenv("SIC_RPC_URL", "http://127.0.0.1:18545"))
    a = ap.parse_args()
    mainnet_ok = os.getenv("SIC_MAINNET", "").strip().lower() in {"1", "true", "yes"}
    assert_rpc_allowed(a.rpc_url, mainnet_authorized=mainnet_ok)
    policy = GuardPolicy(allow_writes=a.allow_writes,
                         has_key=bool(os.getenv("SIC_PRIVATE_KEY")),
                         mainnet_authorized=mainnet_ok,
                         rpc_url=a.rpc_url)
    child_env = {**os.environ, "SIC_RPC_URL": a.rpc_url}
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
            guard_tool_call(a.role, name, arguments, policy=policy)
        except (GuardError, ValueError, RuntimeError) as exc:
            return [TextContent(type="text", text=json.dumps(
                {"blocked_by_guard": f"{type(exc).__name__}: {exc}"}))]
        res = await upstream.request(lambda s: s.call_tool(name, arguments))
        return [TextContent(type="text", text=c.text) for c in res.content
                if isinstance(c, TextContent)]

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
