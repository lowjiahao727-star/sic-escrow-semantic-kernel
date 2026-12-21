"""Semantic Kernel plugin for SIC USDC task escrow.

Wraps the published ``sic-escrow-mcp`` MCP server as a Semantic Kernel
plugin, exposing SIC's quote/post/claim/submit/accept/refund tools to any
Semantic Kernel agent. Safety defaults: read-only unless writes are
explicitly enabled, mainnet refused unless SIC_MAINNET=true, and private
keys are never printed or logged.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from typing import Any

from semantic_kernel import Kernel
from semantic_kernel.connectors.mcp import MCPStdioPlugin

# The 15 tools published by sic-escrow-mcp (v0.1.0).
READ_TOOLS = (
    "sic_config",
    "sic_quote",
    "sic_list_tasks",
    "sic_read_task",
    "sic_preview_resolve",
)
WRITE_TOOLS = (
    "sic_post_task",
    "sic_assign_worker",
    "sic_claim",
    "sic_submit",
    "sic_accept",
    "sic_finalize",
    "sic_dispute",
    "sic_resolve",
    "sic_refund",
    "sic_cancel",
)
ALL_TOOLS = READ_TOOLS + WRITE_TOOLS

BASE_ESCROW = "0x6a156bb17046cb941b79ac7691b242163f98a472"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


@dataclass
class SicSemanticKernelPlugin:
    """A Semantic Kernel integration that loads sic-escrow-mcp via stdio.

    Usage::

        plugin = SicSemanticKernelPlugin(rpc_url=..., escrow=..., usdc=...)
        async with plugin:
            print(await plugin.read_task(1))
            await plugin.post_task(...)   # needs allow_writes=True
    """

    rpc_url: str
    escrow: str = BASE_ESCROW
    usdc: str = BASE_USDC
    allow_writes: bool = False
    private_key: str | None = None
    kernel: Kernel = field(default_factory=Kernel)
    _mcp: MCPStdioPlugin | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        # Safety: only obviously-local/test endpoints are allowed without an
        # explicit opt-in. Any other RPC URL is treated as a live network and
        # refused unless SIC_MAINNET=true. We do not trust the URL string to
        # contain a chain id (e.g. https://mainnet.base.org has no "8453").
        local = (
            "127.0.0.1" in self.rpc_url
            or "localhost" in self.rpc_url
            or "0.0.0.0" in self.rpc_url
            or "anvil" in self.rpc_url.lower()
            or "sepolia" in self.rpc_url.lower()
            or "testnet" in self.rpc_url.lower()
        )
        if not local and os.getenv("SIC_MAINNET") != "true":
            raise ValueError(
                "Live network RPC is refused unless SIC_MAINNET=true is set. "
                "This integration is unaudited; opt in deliberately."
            )

    def _env(self) -> dict[str, str]:
        env = {
            "SIC_RPC_URL": self.rpc_url,
            "SIC_ESCROW_ADDRESS": self.escrow,
            "SIC_USDC_ADDRESS": self.usdc,
            "SIC_MCP_ALLOW_WRITES": "true" if self.allow_writes else "false",
        }
        # Forward a key only when writes are enabled. Prefer the instance's own
        # key (allows two agents with distinct signers in one process); fall back
        # to the environment. It is passed to the MCP process via env, never
        # printed or logged.
        key = self.private_key or os.getenv("SIC_PRIVATE_KEY")
        if self.allow_writes and key:
            env["SIC_PRIVATE_KEY"] = key
        return env

    async def connect(self) -> None:
        self._mcp = MCPStdioPlugin(
            name="SIC",
            command="npx",
            args=["-y", "sic-escrow-mcp"],
            env=self._env(),
            kernel=self.kernel,
        )
        await self._mcp.connect()

    async def close(self) -> None:
        if self._mcp is not None:
            await self._mcp.close()
            self._mcp = None

    async def __aenter__(self) -> "SicSemanticKernelPlugin":
        await self.connect()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    @property
    def tools(self) -> list[str]:
        """Tool names actually loaded from the MCP server."""
        if self._mcp is None:
            return list(ALL_TOOLS)
        return [name for name in ALL_TOOLS if hasattr(self._mcp, name)]

    async def call(self, tool: str, **kwargs: Any) -> str:
        """Call a SIC tool by name and return its text payload.

        Read tools are always allowed. Write tools require ``allow_writes=True``.
        """
        if tool not in ALL_TOOLS:
            raise ValueError(f"Unknown SIC tool: {tool}")
        if tool in WRITE_TOOLS and not self.allow_writes:
            raise PermissionError(
                f"{tool} is a write tool; construct with allow_writes=True to enable it."
            )
        if self._mcp is None:
            raise RuntimeError("Plugin not connected; use 'async with plugin' or call connect().")
        result = await getattr(self._mcp, tool)(**kwargs)
        return _to_text(result)

    # Convenience typed wrappers used by the demo and agents.
    async def config(self) -> str:
        return await self.call("sic_config")

    async def read_task(self, task_id: int) -> str:
        return await self.call("sic_read_task", task_id=task_id)

    async def list_tasks(self) -> str:
        return await self.call("sic_list_tasks")

    async def quote(self, **kwargs: Any) -> str:
        return await self.call("sic_quote", **kwargs)

    async def post_task(self, **kwargs: Any) -> str:
        return await self.call("sic_post_task", **kwargs)

    async def submit(self, **kwargs: Any) -> str:
        return await self.call("sic_submit", **kwargs)

    async def accept(self, **kwargs: Any) -> str:
        return await self.call("sic_accept", **kwargs)


def _to_text(result: Any) -> str:
    """Flatten MCP TextContent results into a plain string."""
    parts: list[str] = []
    for item in result if isinstance(result, (list, tuple)) else [result]:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(str(text))
        else:
            parts.append(str(item))
    return "\n".join(parts)


def register_with_kernel(plugin: SicSemanticKernelPlugin) -> Kernel:
    """Register the loaded SIC MCP plugin onto a Semantic Kernel instance.

    MCPStdioPlugin loads each SIC tool as a Semantic Kernel function on the
    plugin object; callers invoke them through the plugin (e.g.
    ``plugin.sic_config()``) or via a Semantic Kernel agent's tool set.
    """
    if plugin._mcp is None:
        raise RuntimeError("Connect the plugin before registering it with a kernel.")
    return plugin.kernel
