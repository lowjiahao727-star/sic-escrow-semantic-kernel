"""F1 deep attacks: ApprovalManager / FileConsumptionStore immutability & integrity.

Covers the four attack classes requested by the audit:
A. plain attribute mutation on the manager
B. mutation of the underlying store object / journal files
C. lifecycle: mutations after a successful consume cannot revive the token
D. multi-instance and cross-process single-winner + restart replay rejection
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from pathlib import Path

import pytest

from sic_semantic_kernel.approval import (
    ApprovalError,
    FileConsumptionStore,
    InMemoryConsumptionStore,
    token_id,
)
from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
from sic_semantic_kernel.tools import call_tool

KEY = "0x" + "ab" * 32
A = "0x" + "1" * 40
B = "0x" + "2" * 40
SECRET = "APPROVAL_SECRET_123"
KW = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}


class FakeMcp:
    def __init__(self) -> None:
        self.calls = []

    async def call_tool(self, name, **kw):
        self.calls.append((name, kw))
        return type("R", (), {"text": '{"tx":"0x' + "cd" * 32 + '"}', "isError": False})()


def make(journal: Path) -> SicMcpClient:
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=A, usdc=B,
                     role="poster", allow_writes=True, private_key=KEY,
                     approval_required=True, approval_token=SECRET,
                     approval_journal=str(journal))
    c._mcp = FakeMcp()
    c._chain_prober = lambda _u: 31337
    c._frozen = FrozenSecurityConfig(
        role="poster", allow_writes=True, has_key=True, chain_id=31337,
        network="local-anvil", approval_required=True, approval_token=SECRET,
        approval_manager=c.approval_manager, rpc_url=c.rpc_url, secrets=(KEY,))
    return c


def consume(c: SicMcpClient, tok: str):
    return asyncio.run(call_tool(c, "sic_post_task", **KW, approval_token=tok))


# --- A. plain attribute mutation -------------------------------------------

def test_f1_attribute_mutation_rejected(tmp_path):
    c = make(tmp_path / "a.jsonl")
    mgr = c.approval_manager
    with pytest.raises(AttributeError):
        mgr.store = InMemoryConsumptionStore()
    with pytest.raises(AttributeError):
        mgr._secret = b"ATTACKER_SECRET"
    with pytest.raises(AttributeError):
        mgr._store = InMemoryConsumptionStore()
    with pytest.raises(AttributeError):
        mgr.ttl_seconds = 999
    assert not hasattr(mgr, "__dict__")


def test_f1_store_handle_is_consume_only(tmp_path):
    c = make(tmp_path / "a.jsonl")
    handle = c.approval_manager.store
    assert not hasattr(handle, "_seen")
    assert not hasattr(handle, "path")
    assert not hasattr(handle, "_path")
    with pytest.raises(AttributeError):
        handle.consume = lambda _tid: True
    with pytest.raises(AttributeError):
        handle.path = Path("/tmp/evil")


# --- B. underlying object / journal tampering ------------------------------

def test_f1_journal_truncate_fails_closed(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    j.write_bytes(b"")  # attacker truncates the journal
    c2 = make(j)
    with pytest.raises(ApprovalError, match="journal failure"):
        consume(c2, tok)


def test_f1_journal_delete_fails_closed(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    j.unlink()
    c2 = make(j)
    with pytest.raises(ApprovalError, match="journal failure"):
        consume(c2, tok)


def test_f1_anchor_delete_fails_closed(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    Path(str(j) + ".head").unlink()
    c2 = make(j)
    with pytest.raises(ApprovalError, match="journal failure"):
        consume(c2, tok)


def test_f1_anchor_tamper_fails_closed(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    Path(str(j) + ".head").write_text(json.dumps({"h": "0" * 64, "n": 1}))
    c2 = make(j)
    with pytest.raises(ApprovalError, match="journal failure"):
        consume(c2, tok)


def test_f1_edited_journal_line_fails_closed(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    line = json.loads(j.read_text().splitlines()[0])
    line["token_id"] = "f" * 64  # attacker edits the recorded token id
    j.write_text(json.dumps(line, sort_keys=True) + "\n")
    c2 = make(j)
    with pytest.raises(ApprovalError, match="journal failure"):
        consume(c2, tok)


def test_f1_forged_chain_without_secret_fails_closed(tmp_path):
    """A local writer without the approval secret cannot forge a valid chain."""
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    prev, tid, ts = "0" * 64, "1" * 64, 1.0
    h = hashlib.sha256(f"{prev}|{tid}|{ts}".encode()).hexdigest()
    j.write_text(json.dumps({"token_id": tid, "ts": ts, "prev": prev, "h": h}) + "\n")
    Path(str(j) + ".head").write_text(json.dumps({"h": h, "n": 1}))
    c2 = make(j)
    with pytest.raises(ApprovalError, match="journal failure"):
        consume(c2, tok)


# --- C. lifecycle: mutations after consume cannot revive the token ---------

def test_f1_lifecycle_mutations_cannot_revive_consumed_token(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    mgr = c.approval_manager
    tok = mgr.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    for attr, val in (("store", InMemoryConsumptionStore()),
                      ("_secret", b"ATTACKER_SECRET"),
                      ("_store", InMemoryConsumptionStore())):
        with pytest.raises(AttributeError):
            setattr(mgr, attr, val)
    with pytest.raises(AttributeError):
        mgr.store.consume = lambda _tid: True
    c2 = make(j)
    with pytest.raises(ApprovalError, match="already consumed"):
        consume(c2, tok)


# --- D. multi-instance / concurrent / restart ------------------------------

def test_f1_two_managers_same_journal_single_winner(tmp_path):
    j = tmp_path / "a.jsonl"
    s1 = FileConsumptionStore(j, key=SECRET)
    s2 = FileConsumptionStore(j, key=SECRET)
    tid = token_id("token-" + "x" * 30)
    assert s1.consume(tid) is True
    assert s2.consume(tid) is False


def test_f1_concurrent_threads_single_winner(tmp_path):
    j = tmp_path / "a.jsonl"
    store = FileConsumptionStore(j, key=SECRET)
    tid = token_id("concurrent-" + "x" * 30)
    results: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        r = store.consume(tid)
        with lock:
            results.append(r)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1 and results.count(False) == 7


def test_f1_restart_replay_rejected(tmp_path):
    j = tmp_path / "a.jsonl"
    c = make(j)
    tok = c.approval_manager.issue("sic_post_task", KW)
    assert consume(c, tok).error is None
    for _ in range(3):
        c2 = make(j)
        with pytest.raises(ApprovalError, match="already consumed"):
            consume(c2, tok)
