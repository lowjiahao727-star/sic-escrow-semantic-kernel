"""Structured Dispute Preview (P1, module 12).

Never broadcasts a transaction. Extends upstream sic_preview_resolve with
evidence status, roles, dispute amount and exact fund impact for 0/50/100%
(and arbitrary bps), matching the contract's fee/floor rules.
"""

from __future__ import annotations

from typing import Any


def preview_dispute_settlement(task: dict[str, Any], worker_share_bps: int, *,
                               evidence_status: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute a non-transactional settlement preview for a disputed task."""
    if not 0 <= worker_share_bps <= 10_000:
        raise ValueError("workerShareBps must be 0..10000")
    amount = int(task["amount"])
    poster = str(task["poster"])
    worker = str(task["worker"])
    fee_bps = int(task.get("feeBpsSnapshot", 50))
    # Contract: fee = amount * feeBps / 10000 (floor) when worker share > 0;
    # 0 bps resolves to full refund (worker gets 0, poster gets amount).
    fee = (amount * fee_bps) // 10_000 if worker_share_bps > 0 else 0
    distributable = amount - fee
    worker_payout = (distributable * worker_share_bps) // 10_000
    poster_refund = distributable - worker_payout
    return {
        "dry_run": True,
        "broadcast": False,
        "task_id": task.get("id") or task.get("taskId"),
        "status": task.get("statusName"),
        "poster": poster,
        "worker": worker,
        "dispute_amount_base": amount,
        "dispute_amount_usdc": f"{amount / 1e6:.6f}",
        "fee_bps": fee_bps,
        "worker_share_bps": worker_share_bps,
        "fee_base": fee,
        "worker_payout_base": worker_payout,
        "poster_refund_base": poster_refund,
        "worker_payout_usdc": f"{worker_payout / 1e6:.6f}",
        "poster_refund_usdc": f"{poster_refund / 1e6:.6f}",
        "conserved": fee + worker_payout + poster_refund == amount,
        "terminal_status": "Refunded" if worker_share_bps == 0 else (
            "Accepted" if worker_share_bps == 10_000 else "Resolved"),
        "evidence_status": evidence_status or {"verified": None,
                                               "note": "no task evidence manifest supplied"},
    }


def preview_all_ratios(task: dict[str, Any], *,
                       evidence_status: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "dry_run": True,
        "broadcast": False,
        "task_id": task.get("id") or task.get("taskId"),
        "previews": {str(bps): preview_dispute_settlement(task, bps, evidence_status=evidence_status)
                     for bps in (0, 5000, 10000)},
    }
