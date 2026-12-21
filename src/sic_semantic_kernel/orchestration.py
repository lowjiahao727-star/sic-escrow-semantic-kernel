"""Recovery-aware orchestration and idempotency (P1-5, P3-10).

Given the CURRENT on-chain task state, decide the next permitted action. Never
blindly resend a state-changing transaction after an uncertain result: if the
expected state transition did not appear, report an UNRESOLVED transaction for
a human/agent to reconcile via tx hash instead of retrying.

This module is pure decision logic; it takes a task view dict and the agent
role, and returns a next action. No chain access, no signing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .roles import RoleAuthorizationError, authorize

# Status names from the SDK TaskView.statusName (see sdk/src/client.ts).
OPEN = "Open"
ASSIGNED = "Assigned"
SUBMITTED = "Submitted"
ACCEPTED = "Accepted"
FINALIZED = "Finalized"
REFUNDED = "Refunded"
CANCELLED = "Cancelled"
RESOLVED = "Resolved"
TERMINAL = {ACCEPTED, FINALIZED, REFUNDED, CANCELLED, RESOLVED}


@dataclass(frozen=True)
class NextAction:
    tool: str | None
    reason: str
    terminal: bool = False
    unresolved: bool = False


def next_action(task: dict[str, Any], role: str, *, worker_address: str | None = None) -> NextAction:
    """Decide the next action for a role given the current task state.

    `task` is a parsed TaskView: keys id, statusName, worker, poster (strings).
    Returns a tool name to call via the guarded plugin, or a terminal/unresolved
    status. Authorization is checked before returning any state-changing tool.
    """
    status = str(task.get("statusName") or task.get("status") or "")
    if status in TERMINAL:
        return NextAction(tool=None, reason=f"task already terminal ({status})", terminal=True)

    candidate: str | None = None
    if status == OPEN:
        if role == "worker":
            candidate = "sic_claim"
        elif role == "poster":
            candidate = "sic_assign_worker"  # poster may assign a specific worker
    elif status == ASSIGNED:
        if role == "worker":
            candidate = "sic_submit"
    elif status == SUBMITTED:
        if role == "poster":
            candidate = "sic_accept"
        # worker waits for review window; no action
    else:
        return NextAction(tool=None, reason=f"unknown/unexpected status {status!r}", unresolved=True)

    if candidate is None:
        return NextAction(tool=None, reason=f"no action for role '{role}' in status '{status}'")

    try:
        authorize(role, candidate)
    except RoleAuthorizationError as exc:
        return NextAction(tool=None, reason=f"authorization denied: {exc}")
    return NextAction(tool=candidate, reason=f"status={status}, role={role}")


def reconcile_after_uncertain(
    task_before: dict[str, Any],
    task_after: dict[str, Any],
    expected_status: str,
) -> NextAction:
    """After a tx whose response was lost, compare state; do NOT auto-resend."""
    actual = str(task_after.get("statusName") or task_after.get("status") or "")
    if actual == expected_status:
        return NextAction(tool=None, reason="transition confirmed on-chain", terminal=True)
    return NextAction(
        tool=None,
        reason=(
            f"UNRESOLVED: expected status '{expected_status}' but chain shows "
            f"'{actual}'; reconcile by tx hash before any retry"
        ),
        unresolved=True,
    )


# --- Transaction reliability (P1-6): classify outcomes, never blindly retry ---
from enum import Enum


class TxOutcome(str, Enum):
    SUBMIT_FAILED = "submit_failed"      # never broadcast; safe to retry
    CONFIRM_FAILED = "confirm_failed"    # broadcast but receipt failed/reverted
    EXECUTION_FAILED = "execution_failed"  # reverted on-chain
    UNCERTAIN = "uncertain"              # broadcast, response lost; DO NOT retry
    CONFIRMED = "confirmed"              # receipt status 0x1


@dataclass(frozen=True)
class TxAttempt:
    tool: str
    tx_hash: str | None
    outcome: TxOutcome
    detail: str = ""
    onchain_status: str | None = None

    @property
    def retry_safe(self) -> bool:
        # Only a failure BEFORE broadcast is safe to retry. A lost response or
        # a failed receipt may have changed state; retrying could double-pay.
        return self.outcome == TxOutcome.SUBMIT_FAILED

    def to_dict(self) -> dict:
        return {
            "tool": self.tool, "tx_hash": self.tx_hash,
            "outcome": self.outcome.value, "detail": self.detail,
            "onchain_status": self.onchain_status, "retry_safe": self.retry_safe,
        }


# Default retry policy: few attempts, short backoff; only applied when retry_safe.
MAX_RETRIES = 2
RETRY_BACKOFF_SECONDS = 1.0
RPC_TIMEOUT_SECONDS = 10


def classify_outcome(
    *,
    error: str | None,
    tx_hash: str | None,
    receipt_ok: bool | None,
    onchain_status: str | None,
) -> TxAttempt:
    """Classify an uncertain tool result into a retry-safe or unsafe outcome.

    - no tx_hash and an error => broadcast never happened => SUBMIT_FAILED.
    - tx_hash + receipt_ok True => CONFIRMED.
    - tx_hash + receipt_ok False => CONFIRM_FAILED (never auto-retry).
    - tx_hash + receipt_ok None => UNCERTAIN (never auto-retry).
    """
    tool = "unknown"
    if error and not tx_hash:
        outcome = TxOutcome.SUBMIT_FAILED
        detail = error[:200]
    elif tx_hash and receipt_ok is True and onchain_status in ("Accepted", "Finalized", None):
        # D2: receipt 0x1 but task state still Open/Assigned/Submitted is a
        # contradiction -> reconcile, never report CONFIRMED.
        outcome = TxOutcome.CONFIRMED
        detail = "receipt status 0x1"
    elif tx_hash and receipt_ok is False:
        outcome = TxOutcome.CONFIRM_FAILED
        detail = "transaction reverted or receipt failed"
    elif tx_hash and receipt_ok is True and onchain_status not in ("Accepted", "Finalized", None):
        outcome = TxOutcome.UNCERTAIN
        detail = f"RPC disagreement: receipt 0x1 but task status {onchain_status}"
    elif tx_hash and receipt_ok is None:
        outcome = TxOutcome.UNCERTAIN
        detail = "broadcast result lost; reconcile by tx hash"
    elif not error and not tx_hash and receipt_ok is None:
        # D1: no information at all must NEVER be treated as retry-safe.
        outcome = TxOutcome.UNCERTAIN
        detail = "no error, no tx hash, no receipt: unknown result, do not retry"
    else:
        outcome = TxOutcome.SUBMIT_FAILED
        detail = error or "no transaction and no error"
    return TxAttempt(tool=tool, tx_hash=tx_hash, outcome=outcome,
                     detail=detail, onchain_status=onchain_status)


def retry_decision(attempt: TxAttempt) -> str:
    """Return 'retry' only when safe; otherwise 'reconcile' or 'done'."""
    if attempt.outcome == TxOutcome.CONFIRMED:
        return "done"
    if attempt.retry_safe:
        return "retry"
    return "reconcile"
