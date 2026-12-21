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
