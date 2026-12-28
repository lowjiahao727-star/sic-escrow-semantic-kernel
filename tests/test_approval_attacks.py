"""Real attack PoCs against approval token (one-time, bound, expiring)."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from sic_semantic_kernel.approval import (
    ApprovalError,
    ApprovalManager,
    FileConsumptionStore,
    InMemoryConsumptionStore,
)
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool

KEY = "0x" + "ab" * 32
SECRET = "APPROVAL_SECRET_123"
A = "0x" + "1" * 40
B = "0x" + "2" * 40


class FakeMcp:
    def __init__(self): self.calls = []
    async def call_tool(self, name, **kw):
        self.calls.append((name, kw))
        return type("R", (), {"text": '{"tx":"0x'+'cd'*32+'"}', "isError": False})()


def make(ttl=60, journal=None):
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY,
                     approval_required=True, approval_token="APPROVAL_SECRET_123",
                     approval_journal=str(journal or (Path(__import__("tempfile").mkdtemp()) / "approval.jsonl")))
    mgr = ApprovalManager("APPROVAL_SECRET_123", ttl_seconds=ttl,
                          store=FileConsumptionStore(journal or (Path(__import__("tempfile").mkdtemp()) / "approval.jsonl")))
    c.approval_manager = mgr
    c._mcp = FakeMcp()
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", approval_required=True,
        approval_token="APPROVAL_SECRET_123", approval_manager=mgr,
        rpc_url=c.rpc_url, secrets=(KEY,))
    c._chain_prober = lambda _u: 31337
    from sic_semantic_kernel.pre_settlement import offline_task_reader
    c._task_reader = offline_task_reader()
    return c


def test_legitimate_approval_succeeds_then_replay_rejected():
    c = make()
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    r = asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))
    assert r.error is None and len(c._mcp.calls) == 1
    assert all("approval_token" not in k for _, k in c._mcp.calls)
    with pytest.raises(ApprovalError, match="already consumed"):
        asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))
    assert len(c._mcp.calls) == 1


def test_cross_tool_replay_rejected():
    c = make()
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))
    with pytest.raises(ApprovalError):
        asyncio.run(call_tool(c, "sic_accept", taskId="1", approval_token=tok))


def test_cross_parameter_replay_rejected():
    c = make()
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    with pytest.raises(ApprovalError, match="does not match"):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="2", inSeconds="60", spec="x",
                              approval_token=tok))


def test_expired_token_rejected():
    c = make(ttl=1)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw, ttl_seconds=-10)
    with pytest.raises(ApprovalError, match="expired"):
        asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))


def test_static_secret_is_not_an_acceptable_token():
    c = make()
    with pytest.raises(ApprovalError):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x",
                              approval_token="APPROVAL_SECRET_123"))


def test_approval_required_without_journal_fails_closed():
    """Production clients must never silently use in-memory replay store."""
    with pytest.raises(RuntimeError, match="approval_journal"):
        SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY,
                     approval_required=True, approval_token=SECRET)


def test_two_clients_same_secret_durable_store_no_replay(tmp_path):
    """Two client instances sharing a secret cannot both consume one token."""
    j = tmp_path / "approval.jsonl"
    c1, c2 = make(journal=j), make(journal=j)
    _attach(c1, c1.approval_manager); _attach(c2, c2.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c1.approval_manager.issue("sic_post_task", kw)
    assert asyncio.run(call_tool(c1, "sic_post_task", **kw, approval_token=tok)).error is None
    with pytest.raises(ApprovalError, match="already consumed"):
        asyncio.run(call_tool(c2, "sic_post_task", **kw, approval_token=tok))


def _attach(c, mgr):
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", approval_required=True,
        approval_token=SECRET, approval_manager=mgr, rpc_url=c.rpc_url, secrets=(KEY,))


def test_f1_approval_manager_immutable_and_authoritative_secret(tmp_path):
    """F1: public store swap and _secret tamper must be impossible."""
    j = tmp_path / "approval.jsonl"
    c = make(journal=j)
    _attach(c, c.approval_manager)
    mgr = c.approval_manager
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = mgr.issue("sic_post_task", kw)
    assert asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok)).error is None
    # Cannot swap store or secret on the manager object.
    with pytest.raises(AttributeError, match="immutable"):
        mgr.store = InMemoryConsumptionStore()
    with pytest.raises(AttributeError, match="immutable"):
        mgr._secret = b"ATTACKER_SECRET_99"
    # Even if frozen config's approval_token were mutated via reflection,
    # verification uses cfg.approval_token (frozen) — tamper attempt fails
    # because frozen config is immutable; forged token with wrong secret fails.
    forged = ApprovalManager("ATTACKER_SECRET_99", store=mgr.store).issue("sic_post_task", kw)
    with pytest.raises(ApprovalError):
        asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=forged))
