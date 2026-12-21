"""Semantic Kernel client that loads sic-escrow-mcp over stdio."""

from __future__ import annotations

from dataclasses import dataclass, field

from semantic_kernel import Kernel
from semantic_kernel.connectors.mcp import MCPStdioPlugin

from .network import NetworkConfig, NetworkInfo
from .security import assert_rpc_allowed, build_env, redact_url
from .version import MCP_NPX_ARGS

BASE_ESCROW = "0x6a156bb17046cb941b79ac7691b242163f98a472"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


@dataclass
class SicMcpClient:
    """Owns the MCP stdio subprocess connection to sic-escrow-mcp."""

    rpc_url: str
    escrow: str = BASE_ESCROW
    usdc: str = BASE_USDC
    allow_writes: bool = False
    private_key: str | None = field(default=None, repr=False)
    role: str = "observer"
    kernel: Kernel = field(default_factory=Kernel)
    _mcp: MCPStdioPlugin | None = field(default=None, init=False, repr=False)

    def __repr__(self) -> str:
        # rpc_url may embed an API key; never show the raw URL.
        return (f"SicMcpClient(rpc_url={redact_url(self.rpc_url)!r}, "
                f"escrow={self.escrow!r}, usdc={self.usdc!r}, "
                f"role={self.role!r}, allow_writes={self.allow_writes!r}, "
                f"private_key=<redacted>)")

    def __post_init__(self) -> None:
        # Cheap, offline checks at construction. The real eth_chainId probe is
        # deferred to connect() (spec: "validate RPC eth_chainId after
        # connecting"), so unit tests never need a live Anvil.
        assert_rpc_allowed(self.rpc_url)
        if not self.escrow or not self.usdc:
            raise RuntimeError("escrow and usdc addresses are required (no silent defaults)")
        self.network: NetworkInfo | None = None

    def _validate_network(self) -> None:
        # Full validation with a real eth_chainId probe + explicit addresses.
        self.network = NetworkConfig(
            rpc_url=self.rpc_url,
            escrow=self.escrow,
            usdc=self.usdc,
            allow_writes=self.allow_writes,
        ).validate()

    async def connect(self) -> None:
        self._validate_network()
        self._mcp = MCPStdioPlugin(
            name="SIC",
            load_tools=True,    # SK requires this to dispatch by tool name
            command="npx",
            args=list(MCP_NPX_ARGS),
            env=build_env(
                self.rpc_url, self.escrow, self.usdc,
                allow_writes=self.allow_writes, private_key=self.private_key,
                role=self.role,
            ),
            # No kernel=self: raw MCP tools must not be registered on the
            # Kernel that we later hand to an agent via register_with_kernel().
        )
        await self._mcp.connect()

    async def close(self) -> None:
        if self._mcp is not None:
            await self._mcp.close()
            self._mcp = None

    def _mcp_checked(self) -> MCPStdioPlugin:
        """Internal dispatch handle. Do not expose to callers: bypassing
        tools.call_tool() would skip role/key authorization."""
        if self._mcp is None:
            raise RuntimeError("Not connected; use 'async with' or call connect().")
        return self._mcp

    def register_with_kernel(self) -> Kernel:
        """Register ONLY protected SIC wrappers on a Kernel for agents.

        Raw MCP tools are never registered (load_tools=False). Every function
        routes through SicTools.call() with role/key authorization, plus an
        invocation filter as defence in depth.
        """
        self._mcp_checked()  # asserts connected
        from .kernel_guard import ProtectedKernelTools
        from .tools import SicTools
        return ProtectedKernelTools(self, SicTools(self), self.kernel).register()
