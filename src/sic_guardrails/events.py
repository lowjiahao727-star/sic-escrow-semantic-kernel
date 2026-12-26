"""SIC escrow event signatures (from SICEscrow.sol) shared by guardrails.

`SETTLEMENT_EVENTS` maps the 5 settlement tools to their event signature and
data-word layout; `WRITE_TOOL_EVENTS` covers every state-changing tool so an
adapter can verify the exact event emitted by its transaction.
"""
from __future__ import annotations

SETTLEMENT_EVENTS: dict[str, tuple[str, str]] = {
    "sic_accept": ("TaskAccepted(uint256,address,uint256,uint256)", "split"),
    "sic_finalize": ("TaskFinalized(uint256,address,address,uint256,uint256)", "split"),
    "sic_refund": ("TaskRefunded(uint256,address,uint256)", "amount"),
    "sic_cancel": ("TaskCancelled(uint256,address,uint256)", "amount"),
    "sic_resolve": ("DisputeResolved(uint256,address,uint16,uint256,uint256,uint256)", "resolve"),
}

SETTLEMENT_EVENT_SIGNATURES: tuple[str, ...] = tuple(
    sig for sig, _ in SETTLEMENT_EVENTS.values()
)

WRITE_TOOL_EVENTS: dict[str, str] = {
    "sic_post_task": "TaskPosted(uint256,address,uint256,uint64,bytes32,uint16)",
    "sic_assign_worker": "TaskAssigned(uint256,address,address)",
    "sic_claim": "TaskClaimed(uint256,address)",
    "sic_submit": "ResultSubmitted(uint256,address,bytes32)",
    "sic_accept": "TaskAccepted(uint256,address,uint256,uint256)",
    "sic_finalize": "TaskFinalized(uint256,address,address,uint256,uint256)",
    "sic_dispute": "TaskDisputed(uint256,address,bytes32)",
    "sic_resolve": "DisputeResolved(uint256,address,uint16,uint256,uint256,uint256)",
    "sic_refund": "TaskRefunded(uint256,address,uint256)",
    "sic_cancel": "TaskCancelled(uint256,address,uint256)",
}
