"""Guarded MCP stdio proxy: every tool call goes through guard_tool_call first.

Usage: python3 -m sic_guardrails_mcp [--role poster|worker|arbiter|observer]
                                     [--allow-writes] [--rpc-url URL]
Launches official `npx -y sic-escrow-mcp@0.1.0` as a child MCP stdio server,
mirrors tools/list (15 tools) and filters tools/call through
run_guarded_async (guard -> forward -> commit/release/uncertain).
Fail-closed by default (read-only, no key). The upstream child session is
created once and reused; the child env is a strict whitelist.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import sys
from dataclasses import replace

from mcp import StdioServerParameters
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

from sic_guardrails import (
    ALL_TOOLS,
    SETTLEMENT_TOOLS,
    GuardError,
    GuardPolicy,
    run_guarded_async,
)
from sic_guardrails.mcp_call import expected_for
from sic_guardrails.persistent_budget import PersistentBudgetLedger
from sic_guardrails.roles import KEY_BEARING_ROLES, assert_role_key_binding
from sic_guardrails.security import assert_rpc_allowed
from sic_guardrails.tools_helpers import usdc_to_base

from .upstream import UpstreamSession

MCP_CMD = os.getenv("SIC_GUARDRAILS_UPSTREAM_CMD", "npx")
MCP_ARGS = os.getenv("SIC_GUARDRAILS_UPSTREAM_ARGS", "-y sic-escrow-mcp@0.1.0").split()

_ENV_WHITELIST = (
    "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE",
    "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "COMSPEC", "PATHEXT",
    "APPDATA", "LOCALAPPDATA",
)
_SIC_PASSTHROUGH = ("SIC_ESCROW_ADDRESS", "SIC_USDC_ADDRESS",
                    "SIC_MCP_MAX_TASK_USDC", "SIC_MAINNET")


def _blocked(msg: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(
        {"blocked_by_guard": msg}))], isError=True)


async def _authoritative_task_amount(upstream: UpstreamSession, task_id: object) -> int:
    """Read the task amount from the upstream MCP before reserving settlement budget."""
    if task_id is None:
        raise ValueError("taskId required for settlement budget")
    res = await upstream.request(
        lambda s: s.call_tool("sic_read_task", {"taskId": str(task_id)})
    )
    text = ""
    for item in getattr(res, "content", None) or []:
        if isinstance(item, TextContent):
            text = item.text
            break
    if getattr(res, "isError", False):
        raise RuntimeError(f"MCP read task error: {text[:200]}")
    try:
        parsed = json.loads(text)
    except Exception as exc:
        raise RuntimeError(f"MCP read task returned non-JSON: {text[:120]}") from exc
    if not isinstance(parsed, dict):
        raise TypeError("MCP read task response is not a JSON object")
    raw_amount = parsed.get("amount")
    if isinstance(raw_amount, bool) or not isinstance(raw_amount, (str, int)):
        raise TypeError("invalid settlement task amount type")
    try:
        amount = int(raw_amount)
    except (TypeError, ValueError):
        raise ValueError("invalid settlement task amount") from None
    if amount <= 0 or amount > 2**96 - 1:
        raise ValueError("invalid settlement task amount range")
    return amount


def _child_env(a: argparse.Namespace) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_WHITELIST if k in os.environ}
    env["SIC_RPC_URL"] = a.rpc_url
    # The child write switch always mirrors the CLI flag; never trust an
    # inherited SIC_MCP_ALLOW_WRITES value.
    env["SIC_MCP_ALLOW_WRITES"] = "true" if a.allow_writes else "false"
    for k in _SIC_PASSTHROUGH:
        if os.environ.get(k):
            env[k] = os.environ[k]
    # Role key isolation: only write-capable roles with writes enabled get it.
    if a.allow_writes and a.role in KEY_BEARING_ROLES and os.environ.get("SIC_PRIVATE_KEY"):
        env["SIC_PRIVATE_KEY"] = os.environ["SIC_PRIVATE_KEY"]
    return env


def _make_budget() -> PersistentBudgetLedger:
    per_tx = usdc_to_base(os.getenv("SIC_MCP_MAX_TASK_USDC", "5"))
    total = usdc_to_base(os.getenv("SIC_GUARDRAILS_MAX_TOTAL_USDC", "10"))
    journal = (os.getenv("SIC_GUARDRAILS_JOURNAL")
               or str(pathlib.Path.home() / ".sic_guardrails" / "budget.jsonl"))
    key = os.getenv("SIC_GUARDRAILS_JOURNAL_KEY")
    if key:
        return PersistentBudgetLedger(journal_path=journal, key=key,
                                      max_per_tx_base=per_tx, max_cumulative_base=total)
    print("[sic-guardrails-mcp] WARNING: SIC_GUARDRAILS_JOURNAL_KEY not set; "
          "journal integrity is SHA-256 only (tamper-evident, not HMAC).",
          file=sys.stderr)
    return PersistentBudgetLedger(journal_path=journal, allow_unkeyed=True,
                                  max_per_tx_base=per_tx, max_cumulative_base=total)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="observer")
    ap.add_argument("--allow-writes", action="store_true")
    ap.add_argument("--rpc-url", default=os.getenv("SIC_RPC_URL", "http://127.0.0.1:18545"))
    a = ap.parse_args()
    mainnet_ok = os.getenv("SIC_MAINNET", "").strip().lower() in {"1", "true", "yes"}
    assert_rpc_allowed(a.rpc_url, mainnet_authorized=mainnet_ok)
    budget = _make_budget()
    policy = GuardPolicy(allow_writes=a.allow_writes,
                         has_key=bool(os.getenv("SIC_PRIVATE_KEY")),
                         mainnet_authorized=mainnet_ok,
                         rpc_url=a.rpc_url,
                         budget=budget)
    escrow = os.environ.get("SIC_ESCROW_ADDRESS")
    child_env = _child_env(a)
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

        call_policy = policy
        expected = expected_for(name, arguments, a.rpc_url, escrow)
        if name in SETTLEMENT_TOOLS and policy.budget is not None:
            try:
                # Authenticate before the pre-read so the resolver cannot turn
                # a denied write into an extra upstream operation.
                assert_role_key_binding(
                    a.role, name, allow_writes=policy.allow_writes,
                    has_key=policy.has_key, mainnet_authorized=mainnet_ok,
                )
                settlement_amount = await _authoritative_task_amount(
                    upstream, arguments.get("taskId"),
                )
            except (GuardError, ValueError, RuntimeError, TypeError) as exc:
                return _blocked(f"{type(exc).__name__}: {exc}")
            call_policy = replace(
                policy,
                settlement_amount_resolver=lambda _tool, _args: settlement_amount,
            )
            expected["amount_base"] = settlement_amount

        def forward():
            async def _call():
                res = await upstream.request(lambda s: s.call_tool(name, arguments))
                text = ""
                for item in getattr(res, "content", None) or []:
                    if isinstance(item, TextContent):
                        text = item.text
                        break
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
            result = await run_guarded_async(
                a.role, name, arguments, forward, call_policy,
                expected=expected)
        except (GuardError, ValueError, RuntimeError, TypeError) as exc:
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
