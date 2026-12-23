"""F3 deep attack tests: settlement budget TOCTOU / receipt / state / ordering."""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from f3_receipt_helpers import settlement_receipt

from sic_semantic_kernel.budget import BudgetLedger
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool

KEY = "0x" + "ab" * 32
A = "0x" + "1" * 40
B = "0x" + "2" * 40
TX = "0x" + "cd" * 32
PRE = '{"amount":"1000000","statusName":"Submitted"}'
POST = '{"amount":"0","statusName":"Accepted"}'
OK_RESP = '{"tx":"' + TX + '","amount":"0","status":"Accepted"}'


def make(reads, settlement=OK_RESP, receipt=True, approval=False, journal=None,
         budget=None):
    if receipt is True:
        receipt = settlement_receipt("sic_accept", A, 1, 1_000_000)
    b = budget or BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = SicMcpClient(
        rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B, role="poster",
        allow_writes=True, private_key=KEY, budget=b, approval_required=approval,
        approval_token="APPROVAL_SECRET_123" if approval else None,
        approval_journal=str(journal) if journal else None)
    state = {"i": 0}

    async def dispatch(self, name, **kw):
        if name == "sic_read_task":
            i = state["i"]
            state["i"] += 1
            return type("R", (), {"text": reads[min(i, len(reads) - 1)], "isError": False})()
        return type("R", (), {"text": settlement, "isError": False})()

    c._mcp = type("F", (), {"call_tool": dispatch})()
    c._frozen = FrozenSecurityConfig(
        role="poster", allow_writes=True, has_key=True, chain_id=31337,
        network="local-anvil", budget=b, approval_required=approval, escrow=A,
        approval_token="APPROVAL_SECRET_123" if approval else None,
        approval_manager=c.approval_manager, rpc_url=c.rpc_url, secrets=(KEY,))
    c._chain_prober = lambda _u: 31337
    c._receipt_fetcher = (lambda _rpc, _tx: receipt) if not callable(receipt) else receipt
    return c, b


def test_f3_all_evidence_present_commits():
    c, b = make([PRE, POST])
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert r.error is None and b.snapshot()["spent_base"] == 1_000_000


def test_f3_receipt_none_keeps_uncertain():
    c, b = make([PRE, POST], receipt=None)
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "")
    assert b.snapshot()["spent_base"] == 0
    assert b.snapshot()["uncertain_exposure_base"] == 1_000_000


def test_f3_receipt_false_keeps_uncertain():
    bad = settlement_receipt("sic_accept", A, 1, 1_000_000, status="0x0")
    c, b = make([PRE, POST], receipt=bad)
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "")
    assert b.snapshot()["spent_base"] == 0


def test_f3_missing_tx_keeps_uncertain():
    c, b = make([PRE, POST], settlement='{"amount":"1000000","status":"Accepted"}')
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "") and b.snapshot()["spent_base"] == 0


def test_f3_reported_amount_mismatch_keeps_uncertain():
    c, b = make([PRE, POST],
                settlement='{"tx":"' + TX + '","amount":"2000000","status":"Accepted"}')
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "") and b.snapshot()["spent_base"] == 0


def test_f3_post_status_mismatch_keeps_uncertain():
    c, b = make([PRE, PRE], settlement=OK_RESP)
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "") and b.snapshot()["spent_base"] == 0


def test_f3_post_amount_changed_keeps_uncertain():
    post_changed = '{"amount":"9999999","statusName":"Accepted"}'
    c, b = make([PRE, post_changed], settlement=OK_RESP)
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "") and b.snapshot()["spent_base"] == 0


def test_f3_post_read_failure_keeps_uncertain():
    c, b = make([PRE, "not json"], settlement=OK_RESP)
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert "UNCERTAIN" in (r.error or "") and b.snapshot()["spent_base"] == 0


def test_f3_approval_not_consumed_when_settlement_amount_unknown():
    j = Path(tempfile.mkdtemp()) / "approval.jsonl"
    c, _b = make(['{"amount":"0"}'], approval=True, journal=j)
    tok = c.approval_manager.issue("sic_accept", {"taskId": "1"})
    for _ in range(2):
        with pytest.raises(ValueError, match="cannot determine settlement amount"):
            asyncio.run(call_tool(c, "sic_accept", taskId="1", approval_token=tok))
    # The token was never consumed: the second failure is the same ValueError,
    # not ApprovalError("already consumed").


def test_f3_repeat_settlement_does_not_double_commit():
    c, b = make([PRE, POST], settlement=OK_RESP)
    assert asyncio.run(call_tool(c, "sic_accept", taskId="1")).error is None
    # Second call: the chain rejects the state conflict (revert) -> UNCERTAIN,
    # never a second commit.
    c2, b2 = make([PRE, POST], settlement='{"error":"The contract function \\"acceptTask\\" reverted."}')
    r = asyncio.run(call_tool(c2, "sic_accept", taskId="1"))
    assert r.error and b2.snapshot()["spent_base"] == 0
    assert b2.snapshot()["uncertain_exposure_base"] == 1_000_000
    assert b.snapshot()["spent_base"] == 1_000_000
