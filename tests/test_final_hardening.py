"""Final hardening: real dispatch boundary tests (not helper-only)."""
from __future__ import annotations

import asyncio
import concurrent.futures

import pytest
from f3_receipt_helpers import settlement_receipt

from sic_semantic_kernel.budget import BudgetError, BudgetLedger
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.security import GuardError
from sic_semantic_kernel.tools import call_tool, usdc_to_base

KEY = "0x" + "ab" * 32
A = "0x" + "1" * 40
B = "0x" + "2" * 40


class FakeMcp:
    def __init__(self, error=None, result=None):
        self.calls = []
        self.error = error
        self.result = result or {"tx": "0x" + "cd" * 32, "statusName": "Assigned"}
    async def call_tool(self, name, **kw):
        self.calls.append((name, kw))
        if self.error:
            raise self.error
        import json
        return type("R", (), {"text": json.dumps(self.result), "isError": False})()


def make(role="poster", allow=True, key=KEY, budget=None, error=None, result=None):
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role=role, allow_writes=allow, private_key=key, budget=budget)
    c._mcp = FakeMcp(error=error, result=result)
    c._frozen = FrozenSecurityConfig(role=role, allow_writes=allow, has_key=bool(key),
                                     chain_id=31337, network="local-anvil", budget=budget,
                                     escrow=A)
    c._chain_prober = lambda _u: 31337
    return c


def test_frozen_cannot_be_bypassed_by_public_field_mutation():
    c = make(role="observer", allow=False)
    c.role = "poster"; c.allow_writes = True; c.private_key = KEY
    with pytest.raises(GuardError):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert c._mcp.calls == []


def test_mutating_private_key_does_not_change_key_authorization():
    c = make(role="poster", allow=True, key=None)
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=False,
                                     chain_id=31337, network="local-anvil")
    c.private_key = KEY  # public mutation must not grant key capability
    with pytest.raises(GuardError):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))


def test_not_connected_fails_closed():
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B, role="poster",
                     allow_writes=True, private_key=KEY)
    with pytest.raises(RuntimeError, match="not connected"):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))


def test_budget_uncertain_on_unclassified_exception():
    """Without positive NOT_BROADCAST proof, an exception must be UNCERTAIN."""
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = make(budget=b, error=RuntimeError("connection refused"))
    asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    s = b.snapshot()
    assert s["spent_base"] == 0 and len(s["uncertain"]) == 1
    assert s["uncertain_exposure_base"] == 1_000_000


def test_budget_release_on_explicit_not_broadcast():
    class NotBroadcast(RuntimeError):
        error_code = "NOT_BROADCAST"
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = make(budget=b, error=NotBroadcast("validation failed before broadcast"))
    asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    s = b.snapshot()
    assert s["reserved_base"] == 0 and s["uncertain_exposure_base"] == 0 and s["spent_base"] == 0


def test_budget_uncertain_on_broadcast_then_rpc_loss():
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    err = RuntimeError("RPC lost after broadcast 0x" + "ef" * 32)
    c = make(budget=b, error=err)
    asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    s = b.snapshot()
    assert s["reserved_base"] == 0 and s["spent_base"] == 0
    assert len(s["uncertain"]) == 1  # NOT released, NOT spent
    assert "UNCERTAIN" in str(s["decisions"])


def test_budget_commit_on_success():
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = make(budget=b)
    asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert b.snapshot()["spent_base"] == 1_000_000 and b.snapshot()["reserved_base"] == 0


def test_decimal_exact_and_rejects_bad_forms():
    assert usdc_to_base("0.000001") == 1
    assert usdc_to_base("0.000010") == 10
    assert usdc_to_base("1.000000") == 1_000_000
    assert usdc_to_base("1.234567") == 1_234_567
    for bad in ("1.2345678", "NaN", "Infinity", "-1", "0", "1e6", "1,000", "+1", " 1"):
        with pytest.raises(ValueError):
            usdc_to_base(bad)


def test_concurrent_reserve_cannot_exceed_cumulative():
    b = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_500_000)
    def go(_):
        try:
            return b.reserve("poster", "sic_post_task", 1_000_000)
        except BudgetError:
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        rs = list(ex.map(go, range(8)))
    assert sum(1 for r in rs if r) == 1


def test_duplicate_commit_release_rejected():
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    rid = b.reserve("poster", "sic_post_task", 1_000_000)
    b.commit(rid)
    with pytest.raises(BudgetError):
        b.commit(rid)
    with pytest.raises(BudgetError):
        b.release(rid)


def test_non_spend_write_works_without_amount_but_role_enforced():
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = make(role="worker", budget=b)
    r = asyncio.run(call_tool(c, "sic_claim", taskId="1"))
    assert r.calls == [] if hasattr(r, "calls") else True  # ToolResult has no calls
    assert c._mcp.calls[0][0] == "sic_claim"
    assert b.snapshot()["spent_base"] == 0  # non-spend, no budget consumed
    c2 = make(role="observer", allow=False)
    with pytest.raises(GuardError):
        asyncio.run(call_tool(c2, "sic_claim", taskId="1"))


def test_no_secret_leak_in_errors():
    c = make(error=RuntimeError("rpc https://u:SECRET_TOKEN@host/rpc?token=SECRET_TOKEN failed"))
    r = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert "SECRET_TOKEN" not in (r.error or "")


def test_budget_policy_cannot_be_disabled_by_public_field_mutation():
    b = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    c = make(budget=b)
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
                                     chain_id=31337, network="local-anvil", budget=b)
    asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    c.budget = None  # public mutation must not disable budget
    with pytest.raises(BudgetError, match="cumulative"):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert len(c._mcp.calls) == 1


def test_mcp_is_error_does_not_commit_budget():
    class ErrResult:
        isError = True
        def __init__(self):
            self.content = [type("T", (), {"text": '{"isError":true,"error":"reverted"}'})()]
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = make(budget=b)
    c._mcp.call_tool = lambda *a, **k: ErrResult()  # sync isError (no exception)
    r = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert r.error and b.snapshot()["spent_base"] == 0
    assert b.snapshot()["uncertain_exposure_base"] == 1_000_000


def test_amount_base_units_not_multiplied_again():
    b = BudgetLedger(max_per_tx_base=2_000_000, max_cumulative_base=10_000_000)
    c = make(budget=b)
    r = asyncio.run(call_tool(c, "sic_post_task", amount="1000000", inSeconds="60", spec="x"))
    assert r.error is None and b.snapshot()["spent_base"] == 1_000_000


def test_assign_worker_no_amount_required():
    c = make(role="poster", budget=BudgetLedger(max_per_tx_base=10, max_cumulative_base=10))
    r = asyncio.run(call_tool(c, "sic_assign_worker", taskId="1", worker="0x"+"3"*40))
    assert r.error is None and c._mcp.calls[0][0] == "sic_assign_worker"


def test_approval_token_not_forwarded_and_budget_approved():
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000,
                     approval_threshold_base=500_000)
    c = make(budget=b)
    from sic_semantic_kernel.approval import ApprovalManager
    mgr = ApprovalManager("OUT_OF_BAND")
    c.approval_manager = mgr
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", budget=b, approval_required=True, escrow=A,
        approval_token="OUT_OF_BAND", approval_manager=mgr)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    r = asyncio.run(call_tool(c, "sic_post_task", **kw,
                              approval_token=mgr.issue("sic_post_task", kw)))
    assert r.error is None and b.snapshot()["spent_base"] == 1_000_000
    assert all("approval_token" not in kw for _n, kw in c._mcp.calls)


def test_missing_amount_cannot_bypass_budget():
    """Competitor-derived attack: omitting amount must NOT skip budget."""
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)
    c = make(budget=b)
    with pytest.raises(ValueError, match="explicit amount"):
        asyncio.run(call_tool(c, "sic_post_task", inSeconds="60", spec="x"))
    assert c._mcp.calls == [] and b.snapshot()["spent_base"] == 0


def test_settlement_tool_reserves_task_amount():
    """Confirmed #4: accept/finalize/refund/cancel/resolve move locked USDC."""
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=10_000_000)
    c = make(budget=b)
    c._receipt_fetcher = lambda _rpc, _tx: settlement_receipt("sic_accept", A, 1, 2_000_000)
    orig = c._mcp.call_tool
    reads = {"n": 0}
    async def dispatch(name, **kw):
        if name == "sic_read_task":
            reads["n"] += 1
            status = "Submitted" if reads["n"] == 1 else "Accepted"
            amt = "2000000" if reads["n"] == 1 else "0"
            return type("R", (), {"text": '{"id":"1","amount":"' + amt + '","statusName":"' + status + '"}',
                                  "isError": False})()
        return await orig(name, **kw)
    c._mcp.call_tool = dispatch
    r = asyncio.run(call_tool(c, "sic_accept", taskId="1"))
    assert r.error is None and b.snapshot()["spent_base"] == 2_000_000


def test_settlement_tool_fails_closed_if_amount_unknown():
    b = BudgetLedger(max_per_tx_base=10_000_000, max_cumulative_base=10_000_000)
    c = make(budget=b)
    with pytest.raises(ValueError, match="cannot determine settlement amount"):
        asyncio.run(call_tool(c, "sic_cancel", taskId="1"))
    assert all(n != "sic_cancel" for n, _ in c._mcp.calls)  # no write reached MCP
