"""Transaction recovery facade (Round-2 P1).

Combines outcome classification with on-chain receipt lookup so an agent can:
  - record a tx hash (always preserved, never mangled),
  - query its status by hash via eth_getTransactionReceipt,
  - classify the outcome, and
  - get an explicit NEEDS_RECONCILIATION state instead of a fake success/failure.

No signing, no mainnet. Read-only chain lookups only.
"""

from __future__ import annotations

from dataclasses import dataclass

from .onchain import receipt_status as _rpc_receipt_status
from .orchestration import TxAttempt, classify_outcome, retry_decision

TX_HASH_RE = __import__("re").compile(r"^0x[0-9a-fA-F]{64}\Z")


@dataclass(frozen=True)
class RecoveryStatus:
    tx_hash: str
    status: str  # CONFIRMED | FAILED | NEEDS_RECONCILIATION | INVALID_HASH
    receipt_ok: bool | None
    decision: str  # done | retry | reconcile
    detail: str = ""


def verify_hash(tx_hash: str) -> bool:
    """Preserve the full hash; only reject malformed ones."""
    return bool(isinstance(tx_hash, str) and TX_HASH_RE.match(tx_hash))


def status_by_hash(rpc_url: str, tx_hash: str, *,
                   receipt_lookup=_rpc_receipt_status) -> RecoveryStatus:
    """Query a tx by hash and return an explicit, honest status."""
    if not verify_hash(tx_hash):
        return RecoveryStatus(tx_hash, "INVALID_HASH", None, "reconcile", "malformed tx hash")
    try:
        ok = receipt_lookup(rpc_url, tx_hash)
    except Exception:
        return RecoveryStatus(
            tx_hash, "NEEDS_RECONCILIATION", None, "reconcile", "receipt query failed (timeout/error)"
        )
    if ok is True:
        return RecoveryStatus(tx_hash, "CONFIRMED", True, "done", "receipt status 0x1")
    if ok is False:
        return RecoveryStatus(tx_hash, "FAILED", False, "reconcile", "receipt status 0x0 (reverted)")
    # None: pending / no receipt / malformed response — NEVER call it failed.
    return RecoveryStatus(tx_hash, "NEEDS_RECONCILIATION", None, "reconcile", "no receipt yet")


def classify_and_decide(*, error: str | None, tx_hash: str | None,
                        receipt_ok: bool | None, onchain_status: str | None) -> dict:
    """Classify an uncertain write result and return a safe decision."""
    attempt: TxAttempt = classify_outcome(
        error=error, tx_hash=tx_hash, receipt_ok=receipt_ok, onchain_status=onchain_status,
    )
    return {**attempt.to_dict(), "decision": retry_decision(attempt)}
