"""Two-agent helpers built on Semantic Kernel + sic-escrow-mcp.

The MCP server uses one signer per process, so a poster and a worker are two
SicSemanticKernelPlugin instances, each with its own private key.
"""

from __future__ import annotations

from dataclasses import dataclass

from .client import SicMcpClient
from .security import redact_url
from .tools import SicTools, ToolResult, parse_json_tool


@dataclass
class SicSemanticKernelPlugin:
    """Public, high-level plugin used by agents and the demos."""

    rpc_url: str
    escrow: str | None = None
    usdc: str | None = None
    allow_writes: bool = False
    private_key: str | None = None
    role: str = "observer"

    def __repr__(self) -> str:
        # Never leak the key through repr()/logging of this object.
        return (f"SicSemanticKernelPlugin(rpc_url={redact_url(self.rpc_url)!r}, "
                f"escrow={self.escrow!r}, usdc={self.usdc!r}, "
                f"role={self.role!r}, allow_writes={self.allow_writes!r}, "
                f"private_key=<redacted>)")

    def __post_init__(self) -> None:
        # No silent mainnet defaults: contract addresses must be explicit.
        if not self.escrow or not self.usdc:
            raise ValueError(
                "escrow and usdc addresses are required; pass the addresses "
                "from the local deployment output (no silent mainnet defaults)."
            )
        self._client = SicMcpClient(
            rpc_url=self.rpc_url,
            escrow=self.escrow,
            usdc=self.usdc,
            allow_writes=self.allow_writes,
            private_key=self.private_key,
            role=self.role,
        )
        self.tools = SicTools(self._client)

    async def connect(self) -> None:
        await self._client.connect()

    async def close(self) -> None:
        await self._client.close()

    async def __aenter__(self) -> SicSemanticKernelPlugin:
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    @property
    def loaded_tools(self) -> list[str]:
        from .security import ALL_TOOLS
        # The protected tool surface is the pinned 15-tool contract; raw MCP
        # functions are private and never exposed through the agent API.
        return sorted(ALL_TOOLS)

    def register_with_kernel(self):
        """Return the Kernel with the 15 SIC tools loaded for an SK agent."""
        return self._client.register_with_kernel()

    async def call(self, tool: str, **kwargs: object) -> ToolResult:
        return await self.tools.call(tool, **kwargs)

    # Common agent-facing wrappers.
    async def config(self) -> ToolResult:
        return await self.tools.config()

    async def read_task(self, task_id: int | str) -> ToolResult:
        return await self.tools.read_task(task_id)

    async def list_tasks(self) -> ToolResult:
        return await self.tools.list_tasks()

    async def post_task(self, **kwargs: object) -> ToolResult:
        return await self.tools.post_task(**kwargs)  # type: ignore[arg-type]

    async def submit(self, task_id: int | str, result: str) -> ToolResult:
        return await self.tools.submit(task_id, result)

    async def accept(self, task_id: int | str) -> ToolResult:
        return await self.tools.accept(task_id)


async def hire_and_pay(
    *,
    poster: SicSemanticKernelPlugin,
    worker: SicSemanticKernelPlugin,
    amount_usdc: str = "5",
    spec: str = "Write a two-sentence status report on the SIC escrow.",
    result: str = "Done; verified against the spec.",
) -> dict:
    """Run a full poster->worker hire-and-pay flow through both SK plugins."""
    posted = parse_json_tool(await poster.post_task(amount_usdc=amount_usdc, in_seconds="86400", spec=spec))
    task_id = str(posted["taskId"])
    claimed = parse_json_tool(await worker.call("sic_claim", taskId=task_id))
    submitted = parse_json_tool(await worker.submit(task_id, result))
    accepted = parse_json_tool(await poster.accept(task_id))
    return {
        "task_id": task_id,
        "post_tx": posted.get("tx"),
        "claim_tx": claimed.get("tx"),
        "submit_tx": submitted.get("tx"),
        "accept_tx": accepted.get("tx"),
        "status": accepted.get("status"),
    }
