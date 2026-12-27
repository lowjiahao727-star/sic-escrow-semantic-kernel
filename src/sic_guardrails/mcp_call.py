"""Pooled MCP stdio client to `npx -y sic-escrow-mcp@0.1.0` for thin adapters.

- Adapters must actually execute the tool (not just describe forwarding): the
  parsed JSON dict is handed to ``run_guarded`` so the budget reservation is
  committed only on a verified receipt.
- Sessions are pooled per (rpc_url, role, allow_writes) and reused across
  calls in the same process: one stdio child per key, requests serialized
  through a queue (same pattern as sic_guardrails_mcp/upstream.py).
- The child environment is a strict whitelist: unrelated host env vars never
  leak, and SIC_PRIVATE_KEY is forwarded only for write-capable roles when
  allow_writes=True.
"""
from __future__ import annotations

import asyncio
import atexit
import contextlib
import hashlib
import json
import os
import threading
from typing import Any

MCP_CMD = "npx"
MCP_ARGS = ["-y", "sic-escrow-mcp@0.1.0"]

_ENV_WHITELIST = (
    "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE",
    "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "COMSPEC", "PATHEXT",
    "APPDATA", "LOCALAPPDATA",
)
_SIC_ENV_PASSTHROUGH = ("SIC_MAINNET", "SIC_MCP_MAX_TASK_USDC")


def _build_env(*, rpc_url: str, escrow: str | None, usdc: str | None,
               private_key: str | None, allow_writes: bool,
               role: str) -> dict[str, str]:
    from .roles import KEY_BEARING_ROLES

    env = {k: os.environ[k] for k in _ENV_WHITELIST if k in os.environ}
    env["SIC_RPC_URL"] = rpc_url
    if escrow:
        env["SIC_ESCROW_ADDRESS"] = escrow
    if usdc:
        env["SIC_USDC_ADDRESS"] = usdc
    env["SIC_MCP_ALLOW_WRITES"] = "true" if allow_writes else "false"
    for k in _SIC_ENV_PASSTHROUGH:
        if os.environ.get(k):
            env[k] = os.environ[k]
    # Role key isolation: observer never receives a key, and a key is only
    # forwarded for write-capable roles with writes explicitly enabled.
    if allow_writes and role in KEY_BEARING_ROLES and private_key:
        env["SIC_PRIVATE_KEY"] = private_key
    return env


class _CachedSession:
    """Persistent MCP stdio session owned by a dedicated task in the pool loop."""

    def __init__(self, params: Any) -> None:
        self._params = params
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None

    async def _run(self) -> None:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client

        try:
            async with stdio_client(self._params) as (r, w), ClientSession(r, w) as session:
                await session.initialize()
                while True:
                    item = await self._queue.get()
                    if item is None:
                        return
                    fn, fut = item
                    if fut.done():
                        continue
                    try:
                        fut.set_result(await fn(session))
                    except Exception as exc:
                        fut.set_exception(exc)
        except Exception as exc:
            self._fail_pending(exc)
            raise

    def _fail_pending(self, exc: Exception) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            if item is None:
                continue
            _, fut = item
            if not fut.done():
                fut.set_exception(exc)

    async def request(self, fn: Any) -> Any:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        await self._queue.put((fn, fut))
        return await fut

    async def close(self) -> None:
        if self._task is None:
            return
        await self._queue.put(None)
        with contextlib.suppress(Exception):
            await self._task
        self._task = None


_loop: asyncio.AbstractEventLoop | None = None
_pool_lock = threading.Lock()


def _session_cache_key(env: dict[str, str], role: str) -> tuple[str, str, tuple[tuple[str, str], ...]]:
    """Bind a pooled session to its complete child environment.

    Private keys are represented by a one-way fingerprint so the cache key
    never retains secret material in plaintext.  Every other environment value
    is included because it can change the child MCP client's behavior.
    """
    keyed_env: list[tuple[str, str]] = []
    for name, value in sorted(env.items()):
        if name == "SIC_PRIVATE_KEY":
            value = "sha256:" + hashlib.sha256(value.encode()).hexdigest()
        keyed_env.append((name, value))
    return MCP_CMD, role, tuple(keyed_env)


_sessions: dict[tuple[str, str, tuple[tuple[str, str], ...]], _CachedSession] = {}


def _pool_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _pool_lock:
        if _loop is None or not _loop.is_running():
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, name="sic-mcp-loop",
                             daemon=True).start()
        return _loop


def _parse_result(res: Any) -> dict[str, Any]:
    from mcp.types import TextContent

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
                  role: str = "poster", escrow: str | None = None,
                  usdc: str | None = None, private_key: str | None = None,
                  allow_writes: bool = False) -> dict[str, Any]:
    """Synchronously call one SIC tool over a pooled MCP stdio session."""
    from mcp import StdioServerParameters

    env = _build_env(rpc_url=rpc_url, escrow=escrow, usdc=usdc,
                     private_key=private_key, allow_writes=allow_writes, role=role)
    key = _session_cache_key(env, role)
    loop = _pool_loop()
    with _pool_lock:
        sess = _sessions.get(key)
        if sess is None:
            sess = _CachedSession(StdioServerParameters(
                command=MCP_CMD, args=MCP_ARGS, env=env))
            _sessions[key] = sess
    res = asyncio.run_coroutine_threadsafe(
        sess.request(lambda s: s.call_tool(tool, args)), loop).result(timeout=180)
    return _parse_result(res)


def close_mcp_pool() -> None:
    """Close every cached upstream session (shutdown / tests)."""
    loop = _loop
    if loop is None or not loop.is_running():
        return
    with _pool_lock:
        sessions = list(_sessions.values())
        _sessions.clear()
    for sess in sessions:
        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(sess.close(), loop).result(timeout=15)


atexit.register(close_mcp_pool)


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
