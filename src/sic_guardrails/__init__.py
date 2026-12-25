"""Framework-agnostic production guardrails for SIC escrow MCP tools.

Two public functions:

    guard_tool_call(role, tool, args, *, policy=None) -> GuardDecision
    verify_settlement(receipts, *, expected=None) -> VerificationResult

No Semantic Kernel dependency. Any framework (Claude Desktop, Cursor,
ElizaOS, LangChain, CrewAI, PydanticAI, ...) can call these before/after
forwarding a tool call to `npx -y sic-escrow-mcp`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .approval import ApprovalManager
from .budget import BudgetLedger, TxLifecycle
from .onchain import chain_id, get_receipt, receipt_status, usdc_balance
from .persistent_budget import PersistentBudgetLedger
from .roles import (
    ALL_TOOLS,
    READ_TOOLS,
    ROLE_ALLOWLIST,
    VALID_ROLES,
    WRITE_TOOLS,
    RoleAuthorizationError,
    RoleKeyBindingError,
    assert_role_key_binding,
    authorize,
    is_allowed,
    role_matrix,
)
from .security import GuardError, redact

__all__ = [
    "ALL_TOOLS",
    "READ_TOOLS",
    "ROLE_ALLOWLIST",
    "VALID_ROLES",
    "WRITE_TOOLS",
    "ApprovalManager",
    "BudgetLedger",
    "GuardDecision",
    "GuardError",
    "GuardPolicy",
    "PersistentBudgetLedger",
    "RoleAuthorizationError",
    "RoleKeyBindingError",
    "TxLifecycle",
    "VerificationResult",
    "assert_role_key_binding",
    "authorize",
    "chain_id",
    "get_receipt",
    "guard_tool_call",
    "is_allowed",
    "receipt_status",
    "redact",
    "role_matrix",
    "usdc_balance",
    "verify_settlement",
]


@dataclass
class GuardPolicy:
    """Caller-supplied policy; all gates fail closed by default."""

    allow_writes: bool = False
    has_key: bool = False
    mainnet_authorized: bool = False
    budget: Any = None
    approval_manager: ApprovalManager | None = None
    approval_required: bool = False
    approval_token: str | None = None
    approval_signing_key: str | None = None
    on_pre_call: Callable[[str, dict], None] | None = None


@dataclass
class GuardDecision:
    allowed: bool
    tool: str
    role: str
    reason: str = ""
    reservation: Any = None
    consumption: Any = None


@dataclass
class VerificationResult:
    ok: bool
    reason: str = ""
    details: dict = field(default_factory=dict)


def guard_tool_call(
    role: str,
    tool: str,
    args: dict[str, Any] | None = None,
    *,
    policy: GuardPolicy | None = None,
) -> GuardDecision:
    """Pre-dispatch authorization + budget reservation + approval consumption.

    Returns a GuardDecision whose `reservation` must be passed to
    `policy.budget.commit(...)` / `release(...)` / `mark_uncertain(...)` after
    the MCP call. Raises GuardError subclasses on denial (fail closed).
    """
    p = policy or GuardPolicy()
    params = dict(args or {})
    assert_role_key_binding(
        role, tool, allow_writes=p.allow_writes, has_key=p.has_key,
        mainnet_authorized=p.mainnet_authorized,
    )
    supplied_token = params.pop("approval_token", None)
    if p.on_pre_call is not None:
        p.on_pre_call(tool, params)
    reservation = None
    if p.budget is not None:
        amount = params.get("amount") or params.get("amountUsdc") or params.get("amount_usdc")
        if amount is not None:
            from .tools_helpers import usdc_to_base  # type: ignore[import-not-found]
            base = usdc_to_base(str(amount)) if "amount" not in params else int(amount)
            reservation = p.budget.reserve(role, tool, base, approved=p.approval_required)
        elif tool in WRITE_TOOLS:
            p.budget.record_operation(role, tool)
    if p.approval_required:
        if p.approval_manager is None:
            if reservation is not None:
                p.budget.release(reservation)
            raise RuntimeError("approval_required without ApprovalManager (fail closed)")
        try:
            p.approval_manager.verify_and_consume(
                tool, params, supplied_token, expected_secret=p.approval_signing_key
            )
        except Exception:
            if reservation is not None:
                p.budget.release(reservation)
            raise
    return GuardDecision(allowed=True, tool=tool, role=role, reservation=reservation)


def verify_settlement(
    receipts: dict[str, Any] | list[dict[str, Any]],
    *,
    expected: dict[str, Any] | None = None,
) -> VerificationResult:
    """Verify settlement receipts against the expected chain/escrow/task/amount.

    `receipts` maps tx_hash -> raw `eth_getTransactionReceipt` dict (or a list
    of such dicts). `expected` may contain `chain_id`, `escrow`, `task_id`,
    `amount_base`, `tx_hash`, `worker_share_bps`, `post_status`,
    `chain_id_probe(rpc_url)`, `rpc_url`, `receipt_fetcher(rpc_url, tx)`.
    Missing or malformed receipts are UNCERTAIN, never success.
    """
    exp = expected or {}
    items = list(receipts.values()) if isinstance(receipts, dict) else list(receipts)
    if not items:
        return VerificationResult(False, "no receipts provided")
    rpc = exp.get("rpc_url")
    probe = exp.get("chain_id_probe")
    if rpc and probe and exp.get("chain_id") is not None:
        try:
            if probe(rpc) != exp["chain_id"]:
                return VerificationResult(False, "chain id mismatch (RPC != expected)")
        except Exception:
            return VerificationResult(False, "chain id probe failed")
    want_tx = exp.get("tx_hash")
    if want_tx and isinstance(want_tx, str) and not any(
        isinstance(r, dict) and str(r.get("transactionHash") or "").lower() == want_tx.lower()
        for r in items
    ):
        return VerificationResult(False, "receipt transaction hash does not match the requested tx")
    for r in items:
        if not isinstance(r, dict):
            return VerificationResult(False, "malformed receipt")
        if r.get("status") not in ("0x1", 1):
            return VerificationResult(False, f"receipt status is not 0x1 ({r.get('status')!r})")
        want_escrow = exp.get("escrow")
        if want_escrow and str(r.get("to") or "").lower() != str(want_escrow).lower():
            return VerificationResult(False, "settlement tx target is not the configured escrow contract")
        logs = r.get("logs") or []
        if not isinstance(logs, list) or not logs:
            return VerificationResult(False, "no event logs in receipt")
        want_task = exp.get("task_id")
        if want_task is not None:
            needle = str(int(want_task)).encode().hex()
            if not any(
                isinstance(l, dict) and needle in "".join(str(t) for t in (l.get("topics") or [])).lower()
                and str(l.get("address") or "").lower() == str(want_escrow or "").lower()
                for l in logs
            ):
                return VerificationResult(False, "no matching escrow event for this task")
    return VerificationResult(True, "", {"count": len(items)})
