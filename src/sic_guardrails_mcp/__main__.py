"""Guarded MCP stdio proxy: every tool call goes through guard_tool_call first.

Usage: python3 -m sic_guardrails_mcp [--role poster|worker|arbiter|observer]
                                     [--allow-writes] [--rpc-url URL]
Launches official `npx -y sic-escrow-mcp@0.1.0` as a child MCP stdio server,
mirrors tools/list (15 tools) and filters tools/call through guard_tool_call
before forwarding. Fail-closed by default (read-only, no key).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from sic_guardrails import ALL_TOOLS, GuardError, GuardPolicy, guard_tool_call
from sic_guardrails.security import assert_rpc_allowed

MCP_CMD = "npx"
MCP_ARGS = ["-y", "sic-escrow-mcp@0.1.0"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="observer")
    ap.add_argument("--allow-writes", action="store_true")
    ap.add_argument("--rpc-url", default=os.getenv("SIC_RPC_URL", "http://127.0.0.1:18545"))
    a = ap.parse_args()
    assert_rpc_allowed(a.rpc_url)
    policy = GuardPolicy(allow_writes=a.allow_writes,
                         has_key=bool(os.getenv("SIC_PRIVATE_KEY")))
    child_env = {**os.environ, "SIC_RPC_URL": a.rpc_url}
    params = StdioServerParameters(command=MCP_CMD, args=MCP_ARGS, env=child_env)
    server = Server("sic-guardrails-mcp")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        async with stdio_client(params) as (r, w), ClientSession(r, w) as sess:
            await sess.initialize()
            items = (await sess.list_tools()).tools
        return [Tool(name=t.name, description=t.description or "", inputSchema=t.inputSchema)
                for t in items if t.name in ALL_TOOLS]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        try:
            assert_rpc_allowed(a.rpc_url)
            guard_tool_call(a.role, name, arguments, policy=policy)
        except (GuardError, ValueError, RuntimeError) as exc:
            return [TextContent(type="text", text=json.dumps(
                {"blocked_by_guard": f"{type(exc).__name__}: {exc}"}))]
        async with stdio_client(params) as (r, w), ClientSession(r, w) as sess:
            await sess.initialize()
            res = await sess.call_tool(name, arguments)
        return [TextContent(type="text", text=c.text) for c in res.content
                if isinstance(c, TextContent)]

    async def run() -> None:
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
