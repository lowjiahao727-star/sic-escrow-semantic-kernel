"""Framework-agnostic production guardrails for SIC escrow MCP tools.

Public API:

    run_guarded(role, tool, args, forward_fn, policy=None, *, expected=None)
    run_guarded_async(...)  # async variant
    guard_tool_call(role, tool, args, *, policy=None) -> GuardDecision  # low-level primitive
    verify_settlement(receipts, *, expected=None) -> VerificationResult

No Semantic Kernel dependency. Any framework (Claude Desktop, Cursor,
ElizaOS, LangChain, CrewAI, PydanticAI, ...) can call these before/after
forwarding a tool call to `npx -y sic-escrow-mcp`.
"""

from __future__ import annotations

import inspect
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .approval import ApprovalManager
from .budget import BudgetError, BudgetLedger, TxLifecycle
from .events import SETTLEMENT_EVENT_SIGNATURES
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
from .security import GuardError, assert_rpc_allowed, redact

SETTLEMENT_TOOLS = frozenset({
    "sic_accept", "sic_finalize", "sic_refund", "sic_cancel", "sic_resolve",
})

__all__ = [
    "ALL_TOOLS",
    "READ_TOOLS",
    "ROLE_ALLOWLIST",
    "SETTLEMENT_TOOLS",
    "VALID_ROLES",
    "WRITE_TOOLS",
    "ApprovalManager",
    "BudgetError",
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
    "run_guarded",
    "run_guarded_async",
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
    # Must read the authoritative on-chain task amount; user-supplied amount
    # fields are never trusted for settlement budget reservations.
    settlement_amount_resolver: Callable[[str, dict[str, Any]], int] | None = None
    rpc_url: str | None = None


@dataclass
class GuardDecision:
    allowed: bool
    tool: str
    role: str
    reason: str = ""
    reservation: Any = None
    consumption: Any = None
    amount_base: int | None = None


@dataclass
class VerificationResult:
    ok: bool
    reason: str = ""
    details: dict = field(default_factory=dict)


def _validated_amount_base(params: dict[str, Any]) -> int | None:
    """Validate amount/amountUsdc exactly like the upstream parseAmount.

    - `amount` is a base-unit integer STRING matching ^[1-9]\\d*$ (no int,
      no bool, no float);
    - `amountUsdc` / `amount_usdc` is a decimal STRING with at most 6 decimals;
    - passing both is rejected.
    """
    raw_amount = params.get("amount")
    raw_usdc = params.get("amountUsdc")
    raw_usdc2 = params.get("amount_usdc")
    if raw_amount is not None and (raw_usdc is not None or raw_usdc2 is not None):
        raise ValueError("pass amount or amountUsdc, not both")
    if raw_amount is not None:
        if (isinstance(raw_amount, bool) or not isinstance(raw_amount, str)
                or not re.fullmatch(r"[1-9]\d*", raw_amount)):
            raise ValueError("amount must be a base-unit integer string matching ^[1-9]\\d*$")
        return int(raw_amount)
    raw = raw_usdc if raw_usdc is not None else raw_usdc2
    if raw is not None:
        if isinstance(raw, bool) or not isinstance(raw, str):
            raise ValueError("amountUsdc must be a decimal string")
        from .tools_helpers import usdc_to_base
        return usdc_to_base(raw)
    return None


def guard_tool_call(
    role: str,
    tool: str,
    args: dict[str, Any] | None = None,
    *,
    policy: GuardPolicy | None = None,
) -> GuardDecision:
    """Low-level primitive: pre-dispatch authorization + budget reservation.

    **The returned `reservation` MUST be settled by the caller** with
    `policy.budget.commit(...)` / `release(...)` / `mark_uncertain(...)`
    after the MCP call; otherwise the reservation stays held forever.
    Prefer `run_guarded` / `run_guarded_async`, which guard, forward and
    settle the budget in one step. Raises GuardError subclasses on denial.
    """
    p = policy or GuardPolicy()
    rpc_url = p.rpc_url or os.getenv("SIC_RPC_URL")
    if rpc_url:
        assert_rpc_allowed(rpc_url, mainnet_authorized=p.mainnet_authorized)
    params = dict(args or {})
    amount_base = None if tool in SETTLEMENT_TOOLS else _validated_amount_base(params)
    assert_role_key_binding(
        role, tool, allow_writes=p.allow_writes, has_key=p.has_key,
        mainnet_authorized=p.mainnet_authorized,
    )
    supplied_token = params.pop("approval_token", None) or p.approval_token
    if p.on_pre_call is not None:
        p.on_pre_call(tool, params)
    reservation = None
    if p.budget is not None:
        if tool in SETTLEMENT_TOOLS:
            if p.settlement_amount_resolver is None:
                raise BudgetError(
                    "budgeted settlement requires an authoritative settlement amount resolver"
                )
            try:
                amount_base = p.settlement_amount_resolver(tool, dict(params))
            except Exception:
                raise BudgetError(
                    "could not resolve authoritative settlement amount"
                ) from None
            if (isinstance(amount_base, bool) or not isinstance(amount_base, int)
                    or amount_base <= 0):
                raise BudgetError("authoritative settlement amount must be a positive integer")
            reservation = p.budget.reserve(role, tool, amount_base,
                                           approved=p.approval_required)
        elif amount_base is not None:
            reservation = p.budget.reserve(role, tool, amount_base, approved=p.approval_required)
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
    return GuardDecision(
        allowed=True, tool=tool, role=role, reservation=reservation,
        amount_base=amount_base if tool in SETTLEMENT_TOOLS else None,
    )


def _classify_forward_result(
    result: Any, expected: dict[str, Any] | None, tool: str | None = None,
) -> tuple[str, str]:
    """Classify a forward_fn result as commit / release / uncertain."""
    if not isinstance(result, dict):
        return "uncertain", "forward result is not a dict"
    if (result.get("dryRun") is True or result.get("not_broadcast") is True
            or result.get("writesAllowed") is False):
        return "release", "explicitly not broadcast"
    if result.get("error") is not None:
        return "uncertain", "forward returned an error"
    tx = result.get("tx") or result.get("transactionHash")
    receipt = result.get("receipt")
    exp = dict(expected or {})
    if tool and not exp.get("events") and not exp.get("event"):
        from .events import WRITE_TOOL_EVENTS
        sig = WRITE_TOOL_EVENTS.get(tool)
        if sig:
            exp["event"] = sig
    if receipt is None and isinstance(tx, str) and exp.get("receipt_fetcher") and exp.get("rpc_url"):
        try:
            receipt = exp["receipt_fetcher"](exp["rpc_url"], tx)
        except Exception:
            receipt = None
    if tx is None and receipt is None:
        return "release", "no transaction broadcast"
    if not isinstance(receipt, dict):
        return "uncertain", "transaction broadcast without a verified receipt"
    if tx is not None:
        exp.setdefault("tx_hash", tx)
    verdict = verify_settlement([receipt], expected=exp)
    if verdict.ok:
        return "commit", ""
    return "uncertain", verdict.reason or "receipt verification failed"


def _settle_exception(budget: Any, reservation: Any, tool: str, exc: Exception) -> None:
    if reservation is not None and budget is not None:
        if getattr(exc, "error_code", None) == "NOT_BROADCAST":
            budget.release(reservation)
        else:
            budget.mark_uncertain(reservation, tool, str(exc)[:120])


def _settle_result(budget: Any, reservation: Any, tool: str, result: Any,
                   expected: dict[str, Any] | None) -> Any:
    if reservation is not None and budget is not None:
        outcome, reason = _classify_forward_result(result, expected, tool)
        if outcome == "commit":
            budget.commit(reservation)
        elif outcome == "release":
            budget.release(reservation)
        else:
            budget.mark_uncertain(reservation, tool, reason[:120])
    return result


def run_guarded(
    role: str,
    tool: str,
    args: dict[str, Any] | None,
    forward_fn: Callable[[], Any],
    policy: GuardPolicy | None = None,
    *,
    expected: dict[str, Any] | None = None,
) -> Any:
    """Guard, forward, and settle the budget reservation in one call.

    Lifecycle (never inferred from error strings):
      - commit: the forward result carries a 0x1 receipt that passes
        ``verify_settlement`` (missing event -> derived from the tool name);
      - release: the forward result is *explicitly* not broadcast (dryRun /
        not_broadcast / no tx hash) or the forward raises error_code
        ``NOT_BROADCAST``;
      - everything else (timeout, malformed response, tx without receipt)
        is marked UNCERTAIN and is never released.
    """
    p = policy or GuardPolicy()
    decision = guard_tool_call(role, tool, args, policy=p)
    reservation = decision.reservation
    budget = p.budget
    guarded_expected = dict(expected or {})
    if decision.amount_base is not None:
        guarded_expected["amount_base"] = decision.amount_base
    try:
        result = forward_fn()
    except Exception as exc:
        _settle_exception(budget, reservation, tool, exc)
        raise
    if inspect.isawaitable(result):
        async def _await_and_settle() -> Any:
            try:
                awaited = await result
            except Exception as exc:
                _settle_exception(budget, reservation, tool, exc)
                raise
            return _settle_result(budget, reservation, tool, awaited, guarded_expected)
        return _await_and_settle()
    return _settle_result(budget, reservation, tool, result, guarded_expected)


async def run_guarded_async(
    role: str,
    tool: str,
    args: dict[str, Any] | None,
    forward_fn: Callable[[], Any],
    policy: GuardPolicy | None = None,
    *,
    expected: dict[str, Any] | None = None,
) -> Any:
    """Async variant of run_guarded: awaits forward_fn() then settles."""
    p = policy or GuardPolicy()
    decision = guard_tool_call(role, tool, args, policy=p)
    reservation = decision.reservation
    budget = p.budget
    guarded_expected = dict(expected or {})
    if decision.amount_base is not None:
        guarded_expected["amount_base"] = decision.amount_base
    try:
        result = forward_fn()
        if inspect.isawaitable(result):
            result = await result
    except Exception as exc:
        _settle_exception(budget, reservation, tool, exc)
        raise
    return _settle_result(budget, reservation, tool, result, guarded_expected)


def _event_kind(signature: str) -> str | None:
    """Map a settlement event signature to its data-word layout."""
    name = signature.split("(", 1)[0].strip()
    if name in ("TaskAccepted", "TaskFinalized"):
        return "split"
    if name in ("TaskRefunded", "TaskCancelled"):
        return "amount"
    if name == "DisputeResolved":
        return "resolve"
    return None


def verify_settlement(
    receipts: dict[str, Any] | list[dict[str, Any]],
    *,
    expected: dict[str, Any] | None = None,
) -> VerificationResult:
    """Verify settlement receipts against the expected chain/escrow/task/amount.

    `receipts` maps tx_hash -> raw `eth_getTransactionReceipt` dict (or a list
    of such dicts). `expected` may contain `chain_id`, `escrow`, `task_id`,
    `amount_base`, `tx_hash`, `worker_share_bps`, `post_status`,
    `event`/`events` (Solidity event signature(s)), `chain_id_probe(rpc_url)`,
    `rpc_url`, `receipt_fetcher(rpc_url, tx)`.

    When `event`/`events` is given, the receipt must contain a log emitted by
    the escrow contract whose topic0 equals the keccak256 event signature and,
    when `task_id` is given, whose indexed taskId (topic1) equals it exactly.
    `amount_base` (and `worker_share_bps` for resolve) are checked against the
    event data words. Missing or malformed receipts are UNCERTAIN, never
    success. A forged topic or a wrong event signature is rejected.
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

    want_task = exp.get("task_id")
    want_escrow = exp.get("escrow")
    amount_base = exp.get("amount_base")
    worker_share_bps = exp.get("worker_share_bps")
    want_events = exp.get("events")
    if want_events is None and exp.get("event"):
        want_events = [exp["event"]]
    if want_events is None:
        # Task/amount checks without an explicit event signature are refused:
        # accepting arbitrary topic0 would let a forged log pass.
        if want_task is not None or amount_base is not None:
            return VerificationResult(False, "settlement event signature required")
        want_events = list(SETTLEMENT_EVENT_SIGNATURES)
    from .keccak import event_topic
    want_topics: set[str] | None = {event_topic(str(sig)).lower() for sig in want_events}

    for r in items:
        if not isinstance(r, dict):
            return VerificationResult(False, "malformed receipt")
        status = r.get("status")
        if isinstance(status, bool) or status not in ("0x1", 1):
            return VerificationResult(False, f"receipt status is not 0x1 ({status!r})")
        if want_escrow and str(r.get("to") or "").lower() != str(want_escrow).lower():
            return VerificationResult(False, "settlement tx target is not the configured escrow contract")
        logs = r.get("logs") or []
        if not isinstance(logs, list) or not logs:
            return VerificationResult(False, "no event logs in receipt")

        if want_topics is not None or want_task is not None:
            if not want_escrow:
                return VerificationResult(False, "escrow address required for event verification")
            escrow_l = str(want_escrow).lower()
            matched: list[dict] = []
            for l in logs:
                if not isinstance(l, dict):
                    continue
                if str(l.get("address") or "").lower() != escrow_l:
                    continue
                topics = l.get("topics") or []
                if not isinstance(topics, list) or not topics:
                    continue
                if want_topics is not None and str(topics[0]).lower() not in want_topics:
                    continue
                if want_task is not None:
                    if len(topics) < 2:
                        continue
                    try:
                        if int(str(topics[1]), 16) != int(want_task):
                            continue
                    except (TypeError, ValueError):
                        continue
                matched.append(l)
            if not matched:
                return VerificationResult(False, "no matching escrow event (signature/task)")
            if amount_base is not None:
                if not want_events:
                    return VerificationResult(False, "event signature required for amount verification")
                from .keccak import event_topic
                kind_by_topic = {event_topic(str(sig)).lower(): _event_kind(str(sig))
                                 for sig in want_events}
                ok_amt = False
                for l in matched:
                    topics = l.get("topics") or []
                    kind = kind_by_topic.get(str(topics[0]).lower())
                    raw = str(l.get("data") or "")
                    hexdata = raw.removeprefix("0x")
                    if len(hexdata) % 64 != 0:
                        continue
                    try:
                        words = [int(hexdata[i:i + 64], 16) for i in range(0, len(hexdata), 64)]
                    except ValueError:
                        continue
                    if (
                        (kind == "amount" and len(words) == 1 and words[0] == int(amount_base))
                        or (kind == "split" and len(words) == 2 and words[0] + words[1] == int(amount_base))
                        or (
                            kind == "resolve"
                            and len(words) == 4
                            and words[1] + words[2] + words[3] == int(amount_base)
                            and (worker_share_bps is None or int(worker_share_bps) == words[0])
                        )
                    ):
                        ok_amt = True
                if not ok_amt:
                    return VerificationResult(False, "settlement event amounts do not match")
    return VerificationResult(True, "", {"count": len(items)})
