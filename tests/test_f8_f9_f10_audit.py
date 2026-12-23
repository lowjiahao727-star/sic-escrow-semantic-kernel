"""F8/F9/F10 audit regression tests.

F8: persistent budget journal integrity (hash chain + HMAC + anchor).
F9: daily budget attribution across UTC midnight / restart.
F10: approval tokens bound to chain id + escrow + signer.
"""
from __future__ import annotations

import json
import time as time_mod
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sic_semantic_kernel.approval import (
    ApprovalError,
    ApprovalManager,
    FileConsumptionStore,
)
from sic_semantic_kernel.budget import BudgetError, BudgetLedger, TxLifecycle
from sic_semantic_kernel.client import approval_scope
from sic_semantic_kernel.persistent_budget import PersistentBudgetLedger

LIM = {"max_per_tx_base": 10_000_000, "max_cumulative_base": 100_000_000,
       "max_daily_base": 5_000_000}
TEST_KEY = "test-budget-hmac-key-0123456789abcdef"


def _open(j, **kw):
    kw.setdefault("key", TEST_KEY)
    return PersistentBudgetLedger(journal_path=j, **kw, **LIM)


def _lines(j):
    return j.read_text().splitlines()


def _write(j, lines):
    j.write_text("\n".join(lines) + "\n")


def _committed(tmp_path, name="a.jsonl"):
    j = tmp_path / name
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    b.commit(rid)
    return j


# ---------------- F8 ----------------
def test_f8_delete_reserve_line_fails_closed(tmp_path):
    j = _committed(tmp_path)
    _write(j, [ln for ln in _lines(j) if '"kind": "reserve"' not in ln])
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j)


def test_f8_modify_commit_amount_fails_closed(tmp_path):
    j = _committed(tmp_path)
    out = []
    for ln in _lines(j):
        ev = json.loads(ln)
        if ev.get("kind") == "commit":
            ev["amount_base"] = 500_000
        out.append(json.dumps(ev, sort_keys=True))
    _write(j, out)
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j)


def test_f8_insert_forged_event_fails_closed(tmp_path):
    j = tmp_path / "f.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    fake = {"event_id": "forged" + "0" * 58, "ts": 1.0, "kind": "commit",
            "reservation_id": rid, "amount_base": 1}
    _write(j, _lines(j) + [json.dumps(fake, sort_keys=True)])
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j)


def test_f8_reorder_events_fails_closed(tmp_path):
    j = _committed(tmp_path)
    ls = _lines(j)
    _write(j, [ls[1], ls[0]])
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j)


def test_f8_corrupt_middle_line_fails_closed(tmp_path):
    j = _committed(tmp_path)
    ls = _lines(j)
    _write(j, ["{not json", ls[1]])
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j)


def test_f8_deleted_anchor_fails_closed(tmp_path):
    j = _committed(tmp_path)
    Path(str(j) + ".head").unlink()
    with pytest.raises(BudgetError, match="anchor missing"):
        _open(j)


def test_f8_tampered_anchor_fails_closed(tmp_path):
    j = _committed(tmp_path)
    Path(str(j) + ".head").write_text(json.dumps({"h": "0" * 64, "n": 2}))
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j)


def test_f8_hmac_chain_rejects_sha_forgery(tmp_path):
    j = tmp_path / "h.jsonl"
    b = _open(j, key="BUDGET_SECRET_1_0123456789abcdefghij")
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    b.commit(rid)
    # Attacker rewrites the commit amount and recomputes a plain SHA chain
    # (no key) -> HMAC mismatch -> fail closed.
    import hashlib
    out = []
    prev = "0" * 64
    for ln in _lines(j):
        ev = json.loads(ln)
        if ev.get("kind") == "commit":
            ev["amount_base"] = 500_000
        ev["prev"] = prev
        payload = {k: v for k, v in ev.items() if k not in ("prev", "h")}
        msg = f"{prev}|{json.dumps(payload, sort_keys=True, default=str)}".encode()
        ev["h"] = hashlib.sha256(msg).hexdigest()
        prev = ev["h"]
        out.append(json.dumps(ev, sort_keys=True))
    _write(j, out)
    with pytest.raises(BudgetError, match="hash mismatch"):
        _open(j, key="BUDGET_SECRET_1_0123456789abcdefghij")


def test_f8_rollback_journal_and_head_together_is_documented_limit(tmp_path):
    j = tmp_path / "r.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid)
    raw = j.read_bytes()
    head = Path(str(j) + ".head").read_bytes()
    rid2 = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid2)
    j.write_bytes(raw)
    Path(str(j) + ".head").write_bytes(head)
    # Local files rolled back consistently -> indistinguishable from a fresh
    # state; this is the documented limitation (use an external anchor).
    assert _open(j).snapshot()["spent_base"] == 1_000_000


def test_f8_legacy_journal_is_migrated(tmp_path):
    j = tmp_path / "legacy.jsonl"
    # Old format (no prev/h, no .head): two events.
    events = [
        {"event_id": "e1", "ts": 100.0, "kind": "reserve",
         "reservation_id": "r1", "amount_base": 5_000_000, "decision": {}},
        {"event_id": "e2", "ts": 101.0, "kind": "commit",
         "reservation_id": "r1", "amount_base": 5_000_000, "decision": {}},
    ]
    j.write_text("\n".join(json.dumps(e, sort_keys=True) for e in events) + "\n")
    b = _open(j, allow_legacy_migration=True)
    assert b.snapshot()["spent_base"] == 5_000_000
    assert Path(str(j) + ".head").exists()
    # migrated journal now has a chain
    assert '"h":' in _lines(j)[0]


def test_f8_torn_tail_still_ignored(tmp_path):
    j = _committed(tmp_path)
    with j.open("ab") as f:
        f.write(b'{"kind":"commit","reservation_id":"x"')
    assert _open(j).snapshot()["spent_base"] == 5_000_000


# ---------------- F9 ----------------
_REAL_TIME = time_mod.time
_REAL_GMTIME = time_mod.gmtime


def _at(monkeypatch, y, mo, d, h, mi, s):
    t = datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp()
    monkeypatch.setattr(time_mod, "time", lambda: t)
    monkeypatch.setattr(time_mod, "gmtime", lambda secs=None: _REAL_GMTIME(t if secs is None else secs))


def test_f9_commit_after_midnight_counts_to_new_day(tmp_path, monkeypatch):
    j = tmp_path / "a.jsonl"
    _at(monkeypatch, 2026, 1, 1, 23, 59, 50)
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    _at(monkeypatch, 2026, 1, 2, 0, 0, 10)
    b.commit(rid)
    assert b.snapshot()["day"] == "2026-01-02"
    assert b.snapshot()["spent_today_base"] == 5_000_000
    with pytest.raises(BudgetError, match="daily"):
        b.reserve("a", "sic_post_task", 1_000_000)


def test_f9_restart_preserves_spent_today(tmp_path, monkeypatch):
    _at(monkeypatch, 2026, 1, 2, 1, 0, 0)
    j = tmp_path / "b.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    b.commit(rid)
    b2 = _open(j)
    assert b2.snapshot()["day"] == "2026-01-02"
    assert b2.snapshot()["spent_today_base"] == 5_000_000
    with pytest.raises(BudgetError, match="daily"):
        b2.reserve("a", "sic_post_task", 1_000_000)


def test_f9_resolve_uncertain_after_midnight_counts(tmp_path, monkeypatch):
    _at(monkeypatch, 2026, 1, 3, 23, 59, 40)
    j = tmp_path / "c.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    _at(monkeypatch, 2026, 1, 4, 0, 0, 5)
    b.mark_uncertain(rid, "sic_post_task", "lost", lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
    b.resolve_uncertain(rid, commit=True)
    assert b.snapshot()["day"] == "2026-01-04"
    with pytest.raises(BudgetError, match="daily"):
        b.reserve("a", "sic_post_task", 1_000_000)


def test_f9_clock_backwards_does_not_reset_daily(tmp_path, monkeypatch):
    _at(monkeypatch, 2026, 1, 5, 10, 0, 0)
    j = tmp_path / "d.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    b.commit(rid)
    _at(monkeypatch, 2026, 1, 4, 10, 0, 0)
    with pytest.raises(BudgetError, match="daily"):
        b.reserve("a", "sic_post_task", 1_000_000)


def test_f9_in_memory_ledger_also_rolls_day(monkeypatch):
    _at(monkeypatch, 2026, 1, 1, 23, 59, 50)
    b = BudgetLedger(max_per_tx_base=5_000_000, max_cumulative_base=100_000_000,
                     max_daily_base=5_000_000)
    rid = b.reserve("a", "sic_post_task", 5_000_000)
    _at(monkeypatch, 2026, 1, 2, 0, 0, 10)
    b.commit(rid)
    assert b.snapshot()["spent_today_base"] == 5_000_000
    with pytest.raises(BudgetError, match="daily"):
        b.reserve("a", "sic_post_task", 1_000_000)


# ---------------- F10 ----------------
def test_f10_token_is_bound_to_chain_escrow_signer(tmp_path):
    secret = "APPROVAL_SECRET_123"
    scope_a = approval_scope(31337, "0x" + "1" * 40, "0x" + "a" * 40)
    scope_b = approval_scope(8453, "0x" + "2" * 40, "0x" + "b" * 40)
    ma = ApprovalManager(secret, store=FileConsumptionStore(tmp_path / "a.jsonl", key=secret),
                         scope=scope_a)
    mb = ApprovalManager(secret, store=FileConsumptionStore(tmp_path / "b.jsonl", key=secret),
                         scope=scope_b)
    tok = ma.issue("sic_accept", {"taskId": "1"})
    with pytest.raises(ApprovalError, match="does not match"):
        mb.verify_and_consume("sic_accept", {"taskId": "1"}, tok)
    # Same scope accepts.
    ma.verify_and_consume("sic_accept", {"taskId": "1"}, tok)


def test_f10_scope_default_keeps_legacy_behaviour(tmp_path):
    # Without a scope (direct ApprovalManager use) behaviour is unchanged.
    m = ApprovalManager("APPROVAL_SECRET_123")
    tok = m.issue("sic_accept", {"taskId": "1"})
    m.verify_and_consume("sic_accept", {"taskId": "1"}, tok)


def test_mcp_exception_redacts_private_key():
    """F11: exception text from the MCP call must not leak the signing key."""
    import asyncio

    from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
    from sic_semantic_kernel.tools import call_tool

    key = "0x" + "ab" * 32
    escrow = "0x" + "1" * 40
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=escrow, usdc="0x" + "2" * 40,
                     role="poster", allow_writes=True, private_key=key)
    async def boom(self, name, **kw):
        raise RuntimeError("boom key=" + key)
    c._mcp = type("F", (), {"call_tool": boom})()
    c._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
                                     chain_id=31337, network="local-anvil", rpc_url=c.rpc_url,
                                     escrow=escrow, secrets=(key,))
    c._chain_prober = lambda _u: 31337
    r = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1",
                             inSeconds="60", spec="x"))
    assert r.error is not None
    assert key not in r.error
    assert key[2:] not in r.error


# ---------------- F12/F13/F14/F15 (second reverse audit) ----------------
def test_f12_forged_legacy_journal_fails_closed_with_head(tmp_path):
    j = _committed(tmp_path)
    legacy = [
        {"event_id": "x1", "ts": 1.0, "kind": "reserve",
         "reservation_id": "r1", "amount_base": 1, "decision": {}},
        {"event_id": "x2", "ts": 1.0, "kind": "commit",
         "reservation_id": "r1", "amount_base": 1, "decision": {}},
    ]
    j.write_text("\n".join(json.dumps(e, sort_keys=True) for e in legacy) + "\n")
    with pytest.raises(BudgetError, match="legacy budget journal"):
        _open(j)


def test_f12_forged_legacy_journal_fails_closed_without_head(tmp_path):
    j = _committed(tmp_path)
    Path(str(j) + ".head").unlink()
    j.write_text('{"event_id":"x","ts":1.0,"kind":"reserve",'
                 '"reservation_id":"r","amount_base":1,"decision":{}}\n')
    with pytest.raises(BudgetError, match="legacy budget journal"):
        _open(j)


def test_f13_redaction_is_case_insensitive_for_hex_secrets():
    from sic_semantic_kernel.security import redact
    key = "0x" + "ab" * 32
    for form in ("0x" + "AB" * 32, "0x" + "aB" * 32, "AB" * 32,
                 "private_key=0x" + "AB" * 32):
        out = redact(form, secrets=(key,))
        assert "ab" * 16 not in out.lower()
        assert "AB" * 16 not in out.upper() or "[REDACTED]" in out


def test_f14_bearer_token_redacted():
    from sic_semantic_kernel.security import redact
    out = redact("Authorization: Bearer sk_live_abcdef1234567890")
    assert "abcdef1234567890" not in out
    assert "[REDACTED]" in out


def test_f15_reservation_ids_do_not_collide_under_frozen_clock(monkeypatch):
    _at(monkeypatch, 2026, 1, 1, 0, 0, 0)
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000)
    r1 = b.reserve("a", "op", 100)
    r2 = b.reserve("a", "op", 100)
    b.commit(r1)
    r3 = b.reserve("a", "op", 100)
    assert r2 != r3
    assert b.snapshot()["reserved_base"] == 200
    b.commit(r2)
    b.commit(r3)
    assert b.snapshot()["spent_base"] == 300


def test_f10_signer_scope_falls_back_to_key_fingerprint():
    from sic_semantic_kernel.client import _signer_scope_id
    assert _signer_scope_id("0xABC", None) == "0xABC"
    fp = _signer_scope_id(None, "0x" + "ab" * 32)
    assert fp and fp.startswith("keyfp:")
    assert _signer_scope_id(None, "0x" + "ab" * 32) == fp
    assert _signer_scope_id(None, "0x" + "cd" * 32) != fp
    assert _signer_scope_id(None, None) is None


def test_f16_symlink_journal_rejected(tmp_path):
    target = tmp_path / "target.jsonl"
    target.write_text("", encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(target)
    with pytest.raises(BudgetError, match="symlink"):
        PersistentBudgetLedger(journal_path=link, key=TEST_KEY, **LIM)


# ---------------- F17: HMAC enforcement (production mode) ----------------
def test_f17_unkeyed_ledger_rejected_by_default(tmp_path):
    with pytest.raises(BudgetError, match="HMAC key required"):
        PersistentBudgetLedger(journal_path=tmp_path / "u.jsonl", **LIM)


def test_f17_short_key_rejected(tmp_path):
    with pytest.raises(BudgetError, match="at least 32 bytes"):
        PersistentBudgetLedger(journal_path=tmp_path / "s.jsonl", key="short", **LIM)


def test_f17_explicit_test_mode_is_sha_only(tmp_path):
    b = PersistentBudgetLedger(journal_path=tmp_path / "t.jsonl", allow_unkeyed=True, **LIM)
    assert b.integrity_mode == "sha256-test"


def test_f17_rekey_rotates_chain_and_old_key_fails(tmp_path):
    j = tmp_path / "r.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid)
    new_key = "rotated-budget-hmac-key-0123456789abcdef"
    b.rekey(new_key)
    assert b.integrity_mode == "hmac-sha256"
    assert _open(j, key=new_key).snapshot()["spent_base"] == 1_000_000
    with pytest.raises(BudgetError, match="fail closed"):
        _open(j, key=TEST_KEY)


def test_f17_rekey_rejects_short_key(tmp_path):
    b = _open(tmp_path / "k.jsonl")
    with pytest.raises(BudgetError, match="at least 32 bytes"):
        b.rekey("too-short")


def test_f17_client_budget_journal_without_key_fails_closed(tmp_path):
    from sic_semantic_kernel.client import SicMcpClient
    with pytest.raises(BudgetError, match="HMAC key required"):
        SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow="0x" + "1" * 40,
                     usdc="0x" + "2" * 40, role="observer",
                     budget_journal=str(tmp_path / "c.jsonl"))


# ---------------- F18: rekey crash / concurrency ----------------
def test_f18_rekey_crash_after_journal_replace_is_recoverable(tmp_path, monkeypatch):
    j = tmp_path / "r.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid)
    new_key = "rotated-budget-hmac-key-0123456789abcdef"
    monkeypatch.setattr(b, "_write_head",
                        lambda *_a, **_k: (_ for _ in ()).throw(OSError("crash")))
    with pytest.raises(OSError):
        b.rekey(new_key)
    # Both keys fail closed after the half-rotated state.
    with pytest.raises(BudgetError):
        _open(j, key=TEST_KEY)
    with pytest.raises(BudgetError):
        _open(j, key=new_key)
    # Restore the pre-rekey backup and open with the old key.
    restored = PersistentBudgetLedger.restore_from_backup(
        journal_path=j, key=TEST_KEY, **LIM)
    assert restored.snapshot()["spent_base"] == 1_000_000


def _rekey_worker(args):
    j, key, q = args
    try:
        led = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, **LIM)
        led.rekey(key)
        q.put("OK:" + key)
    except BudgetError:
        q.put("DENIED")
    except Exception as exc:
        q.put("ERR:" + type(exc).__name__)


def test_f18_concurrent_rekey_exactly_one_wins(tmp_path):
    import multiprocessing as mp
    import os

    j = tmp_path / "c.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid)
    keys = [f"concurrent-rekey-key-{i}-0123456789abcdef" for i in range(4)]
    ctx = mp.get_context("fork") if os.name != "nt" else mp.get_context("spawn")
    q = ctx.Queue()
    ps = [ctx.Process(target=_rekey_worker, args=((j, k, q),)) for k in keys]
    [p.start() for p in ps]
    [p.join(60) for p in ps]
    results = [q.get() for _ in ps]
    ok = [r for r in results if r.startswith("OK:")]
    assert len(ok) == 1, results
    winner = ok[0].split(":", 1)[1]
    assert _open(j, key=winner).snapshot()["spent_base"] == 1_000_000


# ---------------- F19: head is bound to the active key id ----------------
def test_f19_old_key_rejected_after_rekey_on_empty_journal(tmp_path):
    j = tmp_path / "e.jsonl"
    PersistentBudgetLedger(journal_path=j, key=TEST_KEY, **LIM).rekey(
        "rotated-budget-hmac-key-0123456789abcdef")
    with pytest.raises(BudgetError, match="key id mismatch"):
        PersistentBudgetLedger(journal_path=j, key=TEST_KEY, **LIM)


def test_f19_head_key_id_mismatch_fails_closed(tmp_path):
    j = tmp_path / "k.jsonl"
    b = _open(j)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid)
    head = Path(str(j) + ".head")
    d = json.loads(head.read_text())
    d["kid"] = "0" * 16
    head.write_text(json.dumps(d))
    with pytest.raises(BudgetError, match="key id mismatch"):
        _open(j)
