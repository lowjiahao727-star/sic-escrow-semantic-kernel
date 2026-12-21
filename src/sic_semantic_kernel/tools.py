"""Typed tool accessors for the 15 sic-escrow-mcp tools."""

from __future__ import annotations

import json
import re
from typing import Any

from .client import SicMcpClient
from .security import assert_tool_allowed, redact


def to_text(result: Any, secrets: tuple[str, ...] = ()) -> str:
    """Flatten MCP TextContent results; redact only our own known keys."""
    parts: list[str] = []
    for item in result if isinstance(result, (list, tuple)) else [result]:
        text = getattr(item, "text", None)
        parts.append(str(text) if text is not None else str(item))
    return redact("\n".join(parts), secrets=secrets)


def parse_json_tool(text: str) -> dict:
    """Parse a SIC tool's JSON payload, tolerating surrounding prose."""
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise RuntimeError(f"tool did not return JSON: {text[:200]}")


async def call_tool(client: SicMcpClient, tool: str, **kwargs: Any) -> str:
    """Call a guarded SIC tool. Role authorization happens before dispatch."""
    from .roles import authorize
    assert_tool_allowed(tool, allow_writes=client.allow_writes)
    authorize(client.role, tool)  # application-level, before any MCP call
    secrets = (client.private_key,) if client.private_key else ()
    return to_text(await getattr(client.mcp, tool)(**kwargs), secrets=secrets)


class SicTools:
    """Convenience wrappers bound to one SicMcpClient."""

    def __init__(self, client: SicMcpClient) -> None:
        self.client = client

    async def call(self, tool: str, **kwargs: Any) -> str:
        return await call_tool(self.client, tool, **kwargs)

    async def config(self) -> str:
        return await self.call("sic_config")

    async def list_tasks(self) -> str:
        return await self.call("sic_list_tasks")

    async def read_task(self, task_id: int | str) -> str:
        return await self.call("sic_read_task", taskId=str(task_id))

    async def quote(self, **kwargs: Any) -> str:
        return await self.call("sic_quote", **kwargs)

    async def post_task(self, **kwargs: Any) -> str:
        return await self.call("sic_post_task", **kwargs)

    async def claim(self, task_id: int | str) -> str:
        return await self.call("sic_claim", taskId=str(task_id))

    async def submit(self, task_id: int | str, result: str) -> str:
        return await self.call("sic_submit", taskId=str(task_id), result=result)

    async def accept(self, task_id: int | str) -> str:
        return await self.call("sic_accept", taskId=str(task_id))
