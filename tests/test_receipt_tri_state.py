"""Round-3 P1: Receipt tri-state — missing receipt is NOT a failure."""

from __future__ import annotations

from sic_semantic_kernel import onchain
from sic_semantic_kernel.recovery import status_by_hash

HASH = "0x" + "ab" * 32


def test_receipt_status_true_false_none():
    class FakeResp:
        def __init__(self, data): self._d = data
        def read(self, n=-1): return self._d.encode()[:n] if n and n > 0 else self._d.encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False
    import json
    calls = {"body": None}
    def fake_urlopen(req, timeout=None):
        return FakeResp(json.dumps({"jsonrpc": "2.0", "id": 1, "result": calls["body"]}))
    old = onchain.urllib.request.build_opener
    class FakeOpener:
        def open(self, req, timeout=None): return fake_urlopen(req, timeout=timeout)
    onchain.urllib.request.build_opener = lambda *a, **k: FakeOpener()
    try:
        calls["body"] = {"status": "0x1"}
        assert onchain.receipt_status("http://x", HASH) is True
        calls["body"] = {"status": "0x0"}
        assert onchain.receipt_status("http://x", HASH) is False
        calls["body"] = None
        assert onchain.receipt_status("http://x", HASH) is None  # pending, not failed
        calls["body"] = {"status": "weird"}
        assert onchain.receipt_status("http://x", HASH) is None  # malformed -> reconcile
    finally:
        onchain.urllib.request.build_opener = old


def test_pending_receipt_is_needs_reconciliation():
    s = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: None)
    assert s.status == "NEEDS_RECONCILIATION" and s.decision == "reconcile"
    assert s.receipt_ok is None


def test_reverted_receipt_is_failed():
    s = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: False)
    assert s.status == "FAILED" and s.receipt_ok is False


def test_confirmed_receipt():
    s = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: True)
    assert s.status == "CONFIRMED" and s.decision == "done"


def test_rpc_timeout_is_needs_reconciliation():
    def timeout_lookup(_u, _h): raise TimeoutError("timeout")
    s = status_by_hash("http://x", HASH, receipt_lookup=timeout_lookup)
    assert s.status == "NEEDS_RECONCILIATION" and "timeout" in s.detail


def test_rpc_error_is_needs_reconciliation():
    def err_lookup(_u, _h): raise RuntimeError("connection reset")
    s = status_by_hash("http://x", HASH, receipt_lookup=err_lookup)
    assert s.status == "NEEDS_RECONCILIATION"


def test_malformed_response_is_needs_reconciliation():
    def bad_lookup(_u, _h): raise ValueError("malformed JSON-RPC")
    s = status_by_hash("http://x", HASH, receipt_lookup=bad_lookup)
    assert s.status == "NEEDS_RECONCILIATION"


def test_broadcast_then_confirmed_no_blind_retry():
    pending = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: None)
    confirmed = status_by_hash("http://x", HASH, receipt_lookup=lambda _u, _h: True)
    assert pending.decision == "reconcile" and confirmed.decision == "done"
    assert pending.tx_hash == confirmed.tx_hash == HASH


def test_invalid_hash_never_queried():
    def boom(_u, _h): raise AssertionError("must not query invalid hash")
    s = status_by_hash("http://x", "0x123", receipt_lookup=boom)
    assert s.status == "INVALID_HASH"
