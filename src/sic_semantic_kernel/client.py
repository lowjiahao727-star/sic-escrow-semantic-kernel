"""Semantic Kernel client that loads sic-escrow-mcp over stdio."""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from semantic_kernel import Kernel
from semantic_kernel.connectors.mcp import MCPStdioPlugin

from .approval import ApprovalManager
from .network import NetworkConfig, NetworkInfo, probe_chain_id
from .onchain import get_receipt
from .security import assert_rpc_allowed, build_env, redact, redact_url, resolve_key
from .version import MCP_NPX_ARGS

BASE_ESCROW = "0x6a156bb17046cb941b79ac7691b242163f98a472"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


class _RedactingErrLog:
    """Stderr wrapper: redact secrets from MCP subprocess stderr before it
    reaches our stderr/CI artifacts."""
    def __init__(self, stream=None, secrets: tuple[str, ...] = ()):
        self.stream = stream or sys.stderr
        self.secrets = secrets

    def write(self, text: str):
        from .security import redact
        safe = redact(text, secrets=self.secrets)
        if "http://" in safe or "https://" in safe:
            import re

            from .security import redact_url
            safe = re.sub(r"https?://\S+", lambda m: redact_url(m.group(0)), safe)
        return self.stream.write(safe)

    def flush(self):
        return self.stream.flush()

    def isatty(self):
        return False


@dataclass(frozen=True)
class FrozenSecurityConfig:
    """SINGLE immutable authorization source captured at connect time.

    All authorization boundaries (kernel filter, protected kernel functions,
    SicTools.call_tool, guarded dispatch) MUST read this object via
    client.frozen_config(), never the mutable public dataclass fields.
    """
    role: str
    allow_writes: bool
    has_key: bool
    chain_id: int
    network: str
    approval_required: bool = False
    approval_token: str | None = None
    approval_manager: Any | None = None
    signer: str | None = None
    budget: Any = None  # frozen reference to BudgetLedger (None = no budget configured)
    rpc_url: str = ""
    escrow: str = ""
    usdc: str = ""
    secrets: tuple[str, ...] = ()

    def validate(self) -> None:
        """Fail closed if any required authorization field is missing/invalid."""
        from .roles import VALID_ROLES
        if self.role not in VALID_ROLES:
            raise RuntimeError("invalid frozen role")
        if not isinstance(self.allow_writes, bool) or not isinstance(self.has_key, bool):
            raise TypeError("invalid frozen authorization flags")
        if not isinstance(self.chain_id, int) or self.chain_id <= 0 or not self.network:
            raise RuntimeError("invalid frozen chain identity")
        if self.approval_required and not self.approval_token:
            raise RuntimeError("approval_required without token")


def _signer_scope_id(signer: str | None, key: str | None) -> str | None:
    """Stable signer identifier for the approval scope.

    Prefer the derived address; when eth_account is unavailable fall back to a
    key fingerprint so the token is still bound to the exact signing key.
    """
    if signer:
        return signer
    if key:
        return "keyfp:" + hashlib.sha256(key.encode()).hexdigest()
    return None


def approval_scope(chain_id: int, escrow: str | None, signer: str | None) -> str:
    """F10: bind approval tokens to chain id + escrow + signer."""
    return f"chain={chain_id}|escrow={(escrow or '').lower()}|signer={(signer or '').lower()}"


def _derive_signer(key: str) -> str | None:
    """Best-effort public signer address from a private key (never expose key)."""
    try:
        from eth_account import Account
        return Account.from_key(key).address
    except Exception:
        return None


@dataclass
class SicMcpClient:
    """Owns the MCP stdio subprocess connection to sic-escrow-mcp."""

    rpc_url: str
    escrow: str | None = None
    usdc: str | None = None
    allow_writes: bool = False
    private_key: str | None = field(default=None, repr=False)
    approval_required: bool = False
    approval_token: str | None = None
    approval_manager: Any | None = None
    approval_journal: str | None = None
    budget: Any | None = None  # optional BudgetLedger (duck-typed)
    budget_journal: str | None = None  # if set, auto-creates PersistentBudgetLedger
    role: str = "observer"
    kernel: Kernel = field(default_factory=Kernel)
    _mcp: MCPStdioPlugin | None = field(default=None, init=False, repr=False)
    _frozen: FrozenSecurityConfig | None = field(default=None, init=False, repr=False)
    _chain_prober: Callable[[str], int] = field(default=None, init=False, repr=False)  # type: ignore[assignment]
    _receipt_fetcher: Callable[[str, str], Any] = field(default=None, init=False, repr=False)  # type: ignore[assignment]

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
        if self.budget_journal and self.budget is None:
            from .persistent_budget import PersistentBudgetLedger
            # F8/F17: key the budget journal hash chain with derived secret
            # material (>=32 bytes) so a local writer without it cannot forge
            # a consistent journal. No key -> fail closed (production mode).
            secret = self.private_key or self.approval_token or None
            derived = hashlib.sha256(secret.encode()).hexdigest() if secret else None
            self.budget = PersistentBudgetLedger(
                journal_path=self.budget_journal,
                key=derived,
                max_per_tx_base=10_000_000, max_cumulative_base=100_000_000,
            )
        if self.approval_required:
            # Fail closed: durable one-time consumption is mandatory for
            # approval_required; InMemoryConsumptionStore is test-only and
            # never silently substituted into a production client.
            if not self.approval_journal:
                raise RuntimeError("approval_required requires an explicit approval_journal (no in-memory replay)")
            from .approval import FileConsumptionStore
            # Key the journal chain with the approval secret so a local writer
            # without the secret cannot forge valid consumption records.
            store = FileConsumptionStore(self.approval_journal, key=self.approval_token or None)
            if self.approval_manager is None:
                self.approval_manager = ApprovalManager(self.approval_token or "", store=store)
        self.network: NetworkInfo | None = None
        self._chain_prober = probe_chain_id
        self._receipt_fetcher = get_receipt

    def frozen_config(self) -> FrozenSecurityConfig:
        """Return the single authoritative frozen config, or fail closed."""
        cfg = self._frozen
        if cfg is None:
            raise RuntimeError("not connected; no frozen authorization config")
        cfg.validate()
        return cfg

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
        assert self.network is not None
        # Freeze the security config at connect time. Later mutations of the
        # public fields must NOT change authorization (PHASE 2 A1/A4).
        key = resolve_key(self.private_key)
        signer = _derive_signer(key) if key else None
        if self.approval_required and not self.approval_token:
            raise RuntimeError("approval_required requires an approval secret")
        if self.approval_required:
            store = None
            if self.approval_journal:
                from .approval import FileConsumptionStore
                store = FileConsumptionStore(self.approval_journal, key=self.approval_token)
            self.approval_manager = ApprovalManager(
                self.approval_token or "", store=store,
                scope=approval_scope(self.network.chain_id, self.escrow,
                                     _signer_scope_id(signer, key)),
            )
        else:
            self.approval_manager = None
        self._frozen = FrozenSecurityConfig(
            role=self.role, allow_writes=self.allow_writes,
            has_key=bool(key),
            chain_id=self.network.chain_id, network=self.network.network,
            approval_required=self.approval_required,
            approval_token=self.approval_token,
            approval_manager=self.approval_manager,
            signer=signer,
            budget=self.budget,
            rpc_url=self.rpc_url,
            escrow=self.escrow or "",
            usdc=self.usdc or "",
            secrets=(key,) if key else (),
        )
        self._frozen.validate()
        self._mcp = MCPStdioPlugin(
            name="SIC",
            load_tools=True,    # SK requires this to dispatch by tool name
            command="npx",
            args=list(MCP_NPX_ARGS),
            env=build_env(
                self.rpc_url, self.escrow or "", self.usdc or "",
                allow_writes=self.allow_writes, private_key=self.private_key,
                role=self.role,
            ),
            errlog=_RedactingErrLog(secrets=(self.private_key,) if self.private_key else ()),
            # No kernel=self: raw MCP tools must not be registered on the
            # Kernel that we later hand to an agent via register_with_kernel().
        )
        await self._mcp.connect()

    async def close(self) -> None:
        if self._mcp is not None:
            await self._mcp.close()
            self._mcp = None

    def _mcp_checked(self):
        """Return a RESTRICTED dispatch proxy, not the raw MCP plugin.

        The raw plugin is kept private (self._mcp). Callers (tools.call_tool)
        may only dispatch a tool NAME through this proxy, which re-runs
        role/key authorization before every call. Direct attribute access to
        raw tools (e.g. .sic_post_task) is impossible via this handle.
        """
        if self._mcp is None:
            raise RuntimeError("Not connected; use 'async with' or call connect().")
        cfg = self.frozen_config()
        client = self
        class _GuardedDispatch:
            async def call_tool(self, tool_name: str, **kwargs):
                # SINGLE authoritative gate: role/key/frozen, approval, budget,
                # audit, secrets, chain re-probe ALL enforced in tools.call_tool.
                from .roles import WRITE_TOOLS
                from .tools import call_tool as authorized_call_tool
                if tool_name in WRITE_TOOLS and client._chain_prober(cfg.rpc_url) != cfg.chain_id:
                    raise RuntimeError("chain changed after connection; refusing write")
                result = await authorized_call_tool(client, tool_name, **kwargs)
                if result.error:
                    raise RuntimeError(redact(result.error, secrets=cfg.secrets))
                return result.data
        return _GuardedDispatch()

    async def _raw_mcp_call(self, tool_name: str, **kwargs):
        """Raw MCP call. ONLY tools.call_tool may invoke this (single gate)."""
        if self._mcp is None:
            raise RuntimeError("Not connected; use 'async with' or call connect().")
        return await self._mcp.call_tool(tool_name, **kwargs)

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
