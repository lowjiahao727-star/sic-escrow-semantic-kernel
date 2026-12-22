"""Real attack PoCs against approval token (one-time, bound, expiring)."""
from __future__ import annotations

import asyncio

import pytest

from sic_semantic_kernel.approval import ApprovalError, ApprovalManager
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool

KEY = "0x" + "ab" * 32
A = "0x" + "1" * 40
B = "0x" + "2" * 40


class FakeMcp:
    def __init__(self): self.calls = []
    async def call_tool(self, name, **kw):
        self.calls.append((name, kw))
        return type("R", (), {"content": [type("T", (), {"text": '{"tx":"0x'+'cd'*32+'"}'})()]})()


def make(ttl=60):
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY,
                     approval_required=True, approval_token="APPROVAL_SECRET_123")
    mgr = ApprovalManager("APPROVAL_SECRET_123", ttl_seconds=ttl)
    c.approval_manager = mgr
    c._mcp = FakeMcp()
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", approval_required=True,
        approval_token="APPROVAL_SECRET_123", approval_manager=mgr,
        rpc_url=c.rpc_url, secrets=(KEY,))
    c._chain_prober = lambda _u: 31337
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
