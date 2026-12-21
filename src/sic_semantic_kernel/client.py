"""Semantic Kernel client that loads sic-escrow-mcp over stdio."""

from __future__ import annotations

from dataclasses import dataclass, field

from semantic_kernel import Kernel
from semantic_kernel.connectors.mcp import MCPStdioPlugin

from .security import (
    assert_rpc_allowed,
    build_env,
)

BASE_ESCROW = "0x6a156bb17046cb941b79ac7691b242163f98a472"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


@dataclass
class SicMcpClient:
    """Owns the MCP stdio subprocess connection to sic-escrow-mcp."""

    rpc_url: str
    escrow: str = BASE_ESCROW
    usdc: str = BASE_USDC
    allow_writes: bool = False
    private_key: str | None = None
    kernel: Kernel = field(default_factory=Kernel)
    _mcp: MCPStdioPlugin | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        assert_rpc_allowed(self.rpc_url)

    async def connect(self) -> None:
        self._mcp = MCPStdioPlugin(
            name="SIC",
            command="npx",
            args=["-y", "sic-escrow-mcp"],
            env=build_env(
                self.rpc_url, self.escrow, self.usdc,
                allow_writes=self.allow_writes, private_key=self.private_key,
            ),
            kernel=self.kernel,
        )
        await self._mcp.connect()

    async def close(self) -> None:
        if self._mcp is not None:
            await self._mcp.close()
            self._mcp = None

    @property
    def mcp(self) -> MCPStdioPlugin:
        if self._mcp is None:
            raise RuntimeError("Not connected; use 'async with' or call connect().")
        return self._mcp

    def register_with_kernel(self) -> Kernel:
        """Expose the loaded SIC MCP tools to a Semantic Kernel agent.

        MCPStdioPlugin loads each SIC tool as a function on the plugin object;
        this returns the Kernel they were loaded into, so an SK agent can use
        them as its tool set.
        """
        _ = self.mcp  # asserts connected
        return self.kernel
