"""Persistent upstream MCP stdio session shared by every proxy call.

The guarded proxy (``python3 -m sic_guardrails_mcp``) must not spawn a fresh
``npx -y sic-escrow-mcp`` child for every tools/list or tools/call: that leaks
processes, loses state, and turns each call into a multi-second startup. This
module owns ONE long-lived ClientSession in a dedicated asyncio task; all
requests are serialized through a queue and executed inside that task, so
anyio cancel scopes are always exited by their owning task.
"""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class UpstreamSession:
    """One persistent MCP ClientSession, created lazily and reused."""

    def __init__(self, params: StdioServerParameters) -> None:
        self._params = params
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self.starts = 0

    async def _run(self) -> None:
        try:
            async with stdio_client(self._params) as (r, w), ClientSession(r, w) as session:
                    await session.initialize()
                    self.starts += 1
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

    async def request(self, fn: Callable[[ClientSession], Awaitable[Any]]) -> Any:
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
