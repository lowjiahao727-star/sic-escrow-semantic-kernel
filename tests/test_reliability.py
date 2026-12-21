"""P1-6: transaction recovery, idempotency, outcome classification."""

from __future__ import annotations

from sic_semantic_kernel.orchestration import (
    MAX_RETRIES,
    RPC_TIMEOUT_SECONDS,
    TxOutcome,
    classify_outcome,
    next_action,
    reconcile_after_uncertain,
    retry_decision,
)

HASH = "0x" + "ab" * 32


def test_broadcast_failed_is_retry_safe():
    a = classify_outcome(error="ECONNRESET", tx_hash=None, receipt_ok=None, onchain_status="Open")
    assert a.outcome == TxOutcome.SUBMIT_FAILED and a.retry_safe
    assert retry_decision(a) == "retry"


def test_lost_response_is_never_retried():
    # tx broadcast but client timed out: must reconcile, not resend.
    a = classify_outcome(error="timeout", tx_hash=HASH, receipt_ok=None, onchain_status="Assigned")
    assert a.outcome == TxOutcome.UNCERTAIN and not a.retry_safe
    assert retry_decision(a) == "reconcile"
    assert a.tx_hash == HASH  # hash recorded for manual reconciliation


def test_mcp_error_but_tx_succeeded():
    # MCP returned an error yet the chain shows success: CONFIRMED, not retry.
    a = classify_outcome(error="MCP parse error", tx_hash=HASH, receipt_ok=True, onchain_status="Accepted")
    assert a.outcome == TxOutcome.CONFIRMED
    assert retry_decision(a) == "done"


def test_reverted_tx_never_retried():
    a = classify_outcome(error=None, tx_hash=HASH, receipt_ok=False, onchain_status="Submitted")
    assert a.outcome == TxOutcome.CONFIRM_FAILED and not a.retry_safe
    assert retry_decision(a) == "reconcile"


def test_duplicate_accept_on_terminal_state_is_noop():
    # User double-clicked accept; task already Accepted -> no action, no retry.
    a = next_action({"statusName": "Accepted"}, "poster")
    assert a.tool is None and a.terminal
    r = reconcile_after_uncertain({"statusName": "Submitted"}, {"statusName": "Accepted"}, "Accepted")
    assert r.terminal and not r.unresolved


def test_duplicate_submit_while_already_submitted():
    # Worker submits twice; state already Submitted -> no second submit.
    a = next_action({"statusName": "Submitted"}, "worker")
    assert a.tool is None


def test_state_changed_unexpected_is_unresolved():
    a = reconcile_after_uncertain({"statusName": "Assigned"}, {"statusName": "Refunded"}, "Submitted")
    assert a.unresolved and "UNRESOLVED" in a.reason


def test_network_unavailable_before_broadcast_is_retry_safe():
    a = classify_outcome(error="RPC unreachable", tx_hash=None, receipt_ok=None, onchain_status=None)
    assert a.retry_safe and retry_decision(a) == "retry"


def test_retry_policy_is_bounded():
    assert MAX_RETRIES >= 1 and MAX_RETRIES <= 5
    assert RPC_TIMEOUT_SECONDS > 0


def test_attempt_serializable_no_secret():
    import json
    a = classify_outcome(error="timeout", tx_hash=HASH, receipt_ok=None, onchain_status="Assigned")
    s = json.dumps(a.to_dict())
    assert HASH in s and "PRIVATE_KEY" not in s and "0xSECRET" not in s


# --- Round-2: status-by-hash, explicit UNKNOWN, duplicate-write guards ---
from sic_semantic_kernel.recovery import (
    classify_and_decide,
    status_by_hash,
    verify_hash,
)


def test_status_by_hash_confirmed():
    s = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: True)
    assert s.status == "CONFIRMED" and s.decision == "done"


def test_status_by_hash_failed():
    s = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: False)
    assert s.status == "FAILED" and s.decision == "reconcile"


def test_status_by_hash_unknown_is_not_fake_success():
    s = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: None)
    assert s.status == "NEEDS_RECONCILIATION" and s.decision == "reconcile"
    assert s.tx_hash == HASH  # full hash preserved


def test_invalid_hash_rejected():
    assert not verify_hash("0x123")
    s = status_by_hash("http://x", "bad", receipt_lookup=lambda _u, _h: True)
    assert s.status == "INVALID_HASH"


def test_classify_and_decide_unknown():
    d = classify_and_decide(error="timeout", tx_hash=HASH, receipt_ok=None, onchain_status="Assigned")
    assert d["outcome"] == "uncertain" and d["decision"] == "reconcile"


def test_duplicate_post_guard_via_state():
    # Once a task exists (Open), poster must not post again for the same goal.
    a = next_action({"statusName": "Open", "poster": "0xP"}, "poster")
    assert a.tool == "sic_assign_worker"  # not sic_post_task again


def test_no_blind_retry_on_uncertain():
    d = classify_and_decide(error=None, tx_hash=HASH, receipt_ok=None, onchain_status="Submitted")
    assert d["decision"] == "reconcile" and not d["retry_safe"]


def test_no_information_is_never_retry_safe():
    from sic_semantic_kernel.orchestration import classify_outcome, retry_decision
    a = classify_outcome(error=None, tx_hash=None, receipt_ok=None, onchain_status=None)
    assert a.outcome == "uncertain" and not a.retry_safe and retry_decision(a) == "reconcile"


def test_receipt_confirmed_but_task_open_is_disagreement():
    from sic_semantic_kernel.orchestration import classify_outcome, retry_decision
    a = classify_outcome(error=None, tx_hash=HASH, receipt_ok=True, onchain_status="Open")
    assert a.outcome == "uncertain" and retry_decision(a) == "reconcile"
