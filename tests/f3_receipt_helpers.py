"""Helpers to build synthetic settlement receipts for F3 attribution tests.

Event signatures and data layouts are verified against the deployed
SICEscrow ABI (sic-escrow-mcp dist/abi.js) and contract source.
"""
from __future__ import annotations

from sic_semantic_kernel.keccak import event_topic

SIGS = {
    "sic_accept": ("TaskAccepted(uint256,address,uint256,uint256)", "split"),
    "sic_finalize": ("TaskFinalized(uint256,address,address,uint256,uint256)", "split"),
    "sic_refund": ("TaskRefunded(uint256,address,uint256)", "amount"),
    "sic_cancel": ("TaskCancelled(uint256,address,uint256)", "amount"),
    "sic_resolve": (
        "DisputeResolved(uint256,address,uint16,uint256,uint256,uint256)", "resolve"),
}


DEFAULT_TX = "0x" + "cd" * 32


def settlement_receipt(tool: str, escrow: str, task_id: int, amount: int, *,
                       worker_share_bps: int | None = None,
                       status: str = "0x1", to: str | None = None,
                       topic: str | None = None, log_task_id: int | None = None,
                       log_address: str | None = None,
                       words: list[int] | None = None,
                       tx_hash: str = DEFAULT_TX) -> dict:
    sig, kind = SIGS[tool]
    if words is None:
        if kind == "amount":
            words = [amount]
        elif kind == "split":
            fee = amount // 200
            words = [amount - fee, fee]
        else:
            bps = int(worker_share_bps if worker_share_bps is not None else 6000)
            gross = amount * bps // 10000
            fee = gross // 200
            words = [bps, gross - fee, amount - gross, fee]
    data = "0x" + "".join(f"{w:064x}" for w in words)
    tid = log_task_id if log_task_id is not None else task_id
    log = {
        "address": log_address or escrow,
        "topics": [topic or event_topic(sig), "0x" + format(int(tid), "064x")],
        "data": data,
    }
    return {"status": status, "to": to or escrow,
            "transactionHash": tx_hash, "logs": [log]}
