"""F1-F7 regression tests from independent hostile review."""
from __future__ import annotations

import asyncio

import pytest
from f3_receipt_helpers import settlement_receipt

from sic_semantic_kernel.audit import SettlementFacts, audit_settlement
from sic_semantic_kernel.budget import BudgetLedger
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool, parse_json_tool

KEY = "0x" + "ab" * 32
A, B = "0x" + "1" * 40, "0x" + "2" * 40
TX = "0x" + "cd" * 32


def _client(text, budget=None):
    b = budget or BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY, budget=b)
    c._mcp = type("F", (), {"call_tool": lambda self, n, **k: asyncio.sleep(
        0, result=type("R", (), {"text": text, "isError": False})())})()
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", budget=b, rpc_url=c.rpc_url, secrets=(KEY,))
    c._chain_prober = lambda _u: 31337
    return c, b


def test_f2_parse_json_rejects_non_dict_multi_and_trailing():
    for bad in ('"ok"', "12345", "null", '{"a":1}{"b":2}',
                'MCP note: {"taskId":"7"} trailing prose', '[{"error":"reverted"}]'):
        with pytest.raises(RuntimeError):
            parse_json_tool(bad)
    assert parse_json_tool('{"taskId":"7"}') == {"taskId": "7"}


def test_f2_no_orphan_reservation_on_malformed_json():
    c, b = _client('{"a":1}{"b":2}')
    r = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert r.error and b.snapshot()["reserved_base"] == 0
    assert b.snapshot()["uncertain_exposure_base"] == 1_000_000


def test_f5_legal_spec_with_refusal_word_not_rejected():
    payload = ('{"taskId":"7","tx":"' + TX + '","status":"Open",'
               '"spec":"Task: refusing to pay an invalid invoice is required by policy"}')
    c, b = _client(payload)
    r = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert r.error is None and b.snapshot()["spent_base"] == 1_000_000


def test_f6_empty_receipts_not_all_success():
    facts = SettlementFacts(
        task_id=1, poster="0x" + "1" * 40, worker="0x" + "2" * 40,
        amount_base=1_000_000, fee_bps_snapshot=50, status_name="Accepted",
        poster_before=10_000_000, poster_after=9_000_000,
        worker_before=0, worker_after=995_000,
        treasury_before=0, treasury_after=5_000,
        escrow_before=0, escrow_after=0,
        tx_hashes=(), receipt_statuses=(), expected_steps=4,
    )
    r = audit_settlement(facts)
    assert r.checks["all_receipts_success"] is False


def test_f4_scorecard_rejects_not_verified_and_bad_integrity(monkeypatch, tmp_path):
    from sic_semantic_kernel import scorecard as sc
    monkeypatch.setattr(sc, "ROOT", tmp_path)
    monkeypatch.setattr(sc, "integrated_evaluate", lambda: {
        "summary": {"total": 10, "PASS": 9, "FAIL": 0,
                    "NOT VERIFIED": 1, "NOT RUN": 0, "test_exit_code": 0, "commit": "x"},
        "criteria": [{"id": "C10", "title": "CI", "code_ok": True, "test_ok": True,
                      "evidence_ok": False, "status": "NOT VERIFIED"}],
        "integrity": {"integrity_ok": False, "integrity_ok_local": False,
                      "current_commit": "x"},
    })
    assert sc.main() == 1


def test_f3_settlement_toctou_marks_uncertain():
    """If task amount changes between pre-read and settlement, never commit."""
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY, budget=b)
    state = {"amount": "1000000", "reads": 0}
    async def dispatch(self, name, **kw):
        if name == "sic_read_task":
            state["reads"] += 1
            if state["reads"] == 1:
                return type("R", (), {"text": '{"amount":"1000000","statusName":"Submitted"}', "isError": False})()
            return type("R", (), {"text": '{"amount":"99999999","statusName":"Submitted"}', "isError": False})()
        return type("R", (), {"text": '{"tx":"' + TX + '"}', "isError": False})()
    c._mcp = type("F", (), {"call_tool": dispatch})()
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", budget=b, rpc_url=c.rpc_url, secrets=(KEY,))
    c._chain_prober = lambda _u: 31337
    c._receipt_fetcher = lambda _rpc, _tx: settlement_receipt("sic_accept", A, 1, 1_000_000)
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert r.error and "UNCERTAIN" in r.error
    assert b.snapshot()["spent_base"] == 0
    assert b.snapshot()["uncertain_exposure_base"] == 1_000_000
