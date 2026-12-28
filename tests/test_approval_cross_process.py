"""Cross-process approval token attacks through the REAL call_tool boundary."""
from __future__ import annotations

import asyncio
import multiprocessing
import os

import pytest

from sic_semantic_kernel.approval import (
    ApprovalError,
    token_id,
)
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool

KEY = "0x" + "ab" * 32
A = "0x" + "1" * 40
B = "0x" + "2" * 40
SECRET = "APPROVAL_SECRET_123"


class FakeMcp:
    def __init__(self): self.calls = []
    async def call_tool(self, name, **kw):
        self.calls.append((name, kw))
        return type("R", (), {"text": '{"tx":"0x'+'cd'*32+'"}', "isError": False})()


def make(journal):
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY,
                     approval_required=True, approval_token=SECRET, approval_journal=str(journal))
    c._mcp = FakeMcp()
    c._chain_prober = lambda _u: 31337
    from sic_semantic_kernel.pre_settlement import offline_task_reader
    c._task_reader = offline_task_reader()
    return c


def _attach(c, mgr):
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", approval_required=True,
        approval_token=SECRET, approval_manager=mgr, rpc_url=c.rpc_url, secrets=(KEY,))


def _worker(journal, token, kw, tool="sic_post_task"):
    c = make(journal)
    _attach(c, c.approval_manager)
    try:
        r = asyncio.run(call_tool(c, tool, **kw, approval_token=token))
        return "OK" if r.error is None else "ERR"
    except ApprovalError:
        return "DENIED"


def test_process1_consumes_process2_rejected_and_restart_rejected(tmp_path):
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    assert asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok)).error is None
    ctx = multiprocessing.get_context("fork") if os.name != "nt" else multiprocessing.get_context("spawn")
    with ctx.Pool(2) as pool:
        rs = pool.starmap(_worker, [(j, tok, kw), (j, tok, kw)])
    assert rs == ["DENIED", "DENIED"]
    # "restart": fresh manager/ledger reading the same journal
    c2 = make(j)
    _attach(c2, c2.approval_manager)
    with pytest.raises(ApprovalError, match="already consumed"):
        asyncio.run(call_tool(c2, "sic_post_task", **kw, approval_token=tok))


def test_multiprocess_simultaneous_single_winner(tmp_path):
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    ctx = multiprocessing.get_context("fork") if os.name != "nt" else multiprocessing.get_context("spawn")
    with ctx.Pool(6) as pool:
        rs = pool.starmap(_worker, [(j, tok, kw)] * 6)
    assert rs.count("OK") == 1 and rs.count("DENIED") == 5


def test_cross_tool_and_cross_param_rejected(tmp_path):
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    with pytest.raises(ApprovalError):
        asyncio.run(call_tool(c, "sic_accept", taskId="1", approval_token=tok))
    with pytest.raises(ApprovalError):
        asyncio.run(call_tool(c, "sic_post_task", amountUsdc="2", inSeconds="60", spec="x", approval_token=tok))


def test_expired_rejected(tmp_path):
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw, ttl_seconds=-10)
    with pytest.raises(ApprovalError, match="expired"):
        asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))


def test_journal_write_failure_fails_closed(tmp_path, monkeypatch):
    from sic_semantic_kernel.approval import FileConsumptionStore
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    # store handle is read-only; simulate a failing backend at the class level.
    monkeypatch.setattr(FileConsumptionStore, "consume",
                        lambda self, _tid: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(ApprovalError, match="journal failure"):
        asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))


def test_journal_corruption_does_not_fabricate_consumption(tmp_path):
    j = tmp_path / "approval.jsonl"
    j.write_bytes(b'{"token_id":"bad"\n{"token_id":"' + b"0"*64 + b'"}\n')
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    # F1: a corrupt journal is NOT ignored (that could hide a consumed token);
    # it fails closed and grants no approval.
    with pytest.raises(ApprovalError, match="journal failure"):
        asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))


def test_no_token_leak_in_journal(tmp_path):
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = c.approval_manager.issue("sic_post_task", kw)
    asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok))
    assert tok not in j.read_text() and "APPROVAL_SECRET" not in j.read_text()


def test_torn_consumption_line_cannot_revive_after_append(tmp_path):
    """Confirmed #5: torn tail truncated under lock before next append."""
    j = tmp_path / "approval.jsonl"
    c = make(j)
    _attach(c, c.approval_manager)
    kw = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok_a = c.approval_manager.issue("sic_post_task", kw)
    ok = c.approval_manager.store.consume(token_id(tok_a))
    assert ok is True
    # Simulate a crash leaving a torn final line, then another process appends.
    with j.open("ab") as f:
        f.write(b'{"token_id":"' + b"a" * 64 + b'"')
    tok_b = c.approval_manager.issue("sic_post_task", kw)
    assert asyncio.run(call_tool(c, "sic_post_task", **kw, approval_token=tok_b)).error is None
    c2 = make(j)
    _attach(c2, c2.approval_manager)
    with pytest.raises(ApprovalError, match="already consumed"):
        asyncio.run(call_tool(c2, "sic_post_task", **kw, approval_token=tok_a))
