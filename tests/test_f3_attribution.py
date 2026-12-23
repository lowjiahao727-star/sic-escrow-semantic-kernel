"""F3 attribution: a successful receipt is not enough — the tx must belong to
THIS task, THIS contract, THIS chain and THIS settlement operation."""
from __future__ import annotations

import asyncio

from f3_receipt_helpers import settlement_receipt

from sic_semantic_kernel.budget import BudgetLedger
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool

KEY = "0x" + "ab" * 32
A = "0x" + "1" * 40
B = "0x" + "2" * 40
TX = "0x" + "cd" * 32
AMOUNT = 1_000_000
PRE = '{"amount":"1000000","statusName":"Submitted"}'
POST = '{"amount":"0","statusName":"Accepted"}'
OK = '{"tx":"' + TX + '","amount":"0","status":"Accepted"}'


def make(*, receipt, reads=None, settlement=OK, chain_id=31337, probed=31337,
         escrow=A, role="poster"):
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=escrow, usdc=B, role=role,
                     allow_writes=True, private_key=KEY, budget=b)
    reads = reads or [PRE, POST]
    state = {"i": 0}

    async def dispatch(self, name, **kw):
        if name == "sic_read_task":
            i = state["i"]
            state["i"] += 1
            return type("R", (), {"text": reads[min(i, len(reads) - 1)], "isError": False})()
        return type("R", (), {"text": settlement, "isError": False})()

    c._mcp = type("F", (), {"call_tool": dispatch})()
    c._frozen = FrozenSecurityConfig(role=role, allow_writes=True, has_key=True,
        chain_id=chain_id, network="local-anvil", budget=b, escrow=escrow,
        rpc_url=c.rpc_url, secrets=(KEY,))
    c._chain_prober = lambda _u: probed
    c._receipt_fetcher = lambda _rpc, _tx: receipt
    return c, b


def _run(c):
    return asyncio.run(call_tool(c, "sic_accept", taskId="1"))


def _assert_uncertain(c, b, r):
    assert "UNCERTAIN" in (r.error or "")
    assert b.snapshot()["spent_base"] == 0
    assert b.snapshot()["uncertain_exposure_base"] == AMOUNT


def test_f3_valid_attributed_receipt_commits():
    c, b = make(receipt=settlement_receipt("sic_accept", A, 1, AMOUNT))
    r = _run(c)
    assert r.error is None and b.snapshot()["spent_base"] == AMOUNT


def test_f3_receipt_without_expected_event_rejected():
    rec = {"status": "0x1", "to": A, "logs": []}
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_event_for_other_task_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT, log_task_id=2)
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_log_from_other_contract_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT, log_address="0x" + "9" * 40)
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_tx_to_other_contract_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT, to="0x" + "8" * 40)
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_wrong_chain_rejected():
    c, b = make(receipt=settlement_receipt("sic_accept", A, 1, AMOUNT),
                chain_id=31337, probed=8453)
    _assert_uncertain(c, b, _run(c))


def test_f3_wrong_event_type_rejected():
    # A valid TaskRefunded log for the same task is NOT an accept settlement.
    rec = settlement_receipt("sic_refund", A, 1, AMOUNT)
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_event_amount_mismatch_rejected():
    rec = settlement_receipt("sic_accept", A, 1, 2_000_000)
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_resolve_bps_mismatch_rejected():
    pre = '{"amount":"1000000","statusName":"Disputed"}'
    post = '{"amount":"0","statusName":"Resolved"}'
    ok = '{"tx":"' + TX + '","amount":"0","status":"Resolved"}'
    wrong = settlement_receipt("sic_resolve", A, 1, AMOUNT, worker_share_bps=5000)
    c, b = make(receipt=wrong, reads=[pre, post], settlement=ok, role="arbiter")
    r = asyncio.run(call_tool(c, "sic_resolve", taskId="1", workerShareBps=6000))
    _assert_uncertain(c, b, r)


def test_f3_resolve_matching_bps_commits():
    pre = '{"amount":"1000000","statusName":"Disputed"}'
    post = '{"amount":"0","statusName":"Resolved"}'
    ok = '{"tx":"' + TX + '","amount":"0","status":"Resolved"}'
    good = settlement_receipt("sic_resolve", A, 1, AMOUNT, worker_share_bps=6000)
    c, b = make(receipt=good, reads=[pre, post], settlement=ok, role="arbiter")
    r = asyncio.run(call_tool(c, "sic_resolve", taskId="1", workerShareBps=6000))
    assert r.error is None and b.snapshot()["spent_base"] == AMOUNT


def test_f3_replayed_old_tx_prestate_mismatch_rejected():
    # The task is already Accepted (pre-status), so this "settlement" cannot
    # be a fresh accept — even with a valid receipt/event.
    already = '{"amount":"1000000","statusName":"Accepted"}'
    c, b = make(receipt=settlement_receipt("sic_accept", A, 1, AMOUNT),
                reads=[already, already])
    _assert_uncertain(c, b, _run(c))


def test_f3_receipt_not_found_rejected():
    c, b = make(receipt=None)
    _assert_uncertain(c, b, _run(c))


def test_f3_reverted_receipt_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT, status="0x0")
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_receipt_txhash_mismatch_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT, tx_hash="0x" + "ee" * 32)
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_multiple_conflicting_events_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT)
    rec["logs"].append(rec["logs"][0])  # duplicate identical event
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_malformed_receipt_status_rejected():
    rec = settlement_receipt("sic_accept", A, 1, AMOUNT, status="0x2")
    c, b = make(receipt=rec)
    _assert_uncertain(c, b, _run(c))


def test_f3_resolve_zero_bps_terminal_refunded():
    pre = '{"amount":"1000000","statusName":"Disputed"}'
    post = '{"amount":"0","statusName":"Refunded"}'
    ok = '{"tx":"' + TX + '","amount":"0","status":"Refunded"}'
    rec = settlement_receipt("sic_resolve", A, 1, AMOUNT, worker_share_bps=0)
    c, b = make(receipt=rec, reads=[pre, post], settlement=ok, role="arbiter")
    r = asyncio.run(call_tool(c, "sic_resolve", taskId="1", workerShareBps=0))
    assert r.error is None and b.snapshot()["spent_base"] == AMOUNT


def test_f3_resolve_full_bps_terminal_accepted():
    pre = '{"amount":"1000000","statusName":"Disputed"}'
    post = '{"amount":"0","statusName":"Accepted"}'
    ok = '{"tx":"' + TX + '","amount":"0","status":"Accepted"}'
    rec = settlement_receipt("sic_resolve", A, 1, AMOUNT, worker_share_bps=10000)
    c, b = make(receipt=rec, reads=[pre, post], settlement=ok, role="arbiter")
    r = asyncio.run(call_tool(c, "sic_resolve", taskId="1", workerShareBps=10000))
    assert r.error is None and b.snapshot()["spent_base"] == AMOUNT
