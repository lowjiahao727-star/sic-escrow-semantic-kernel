"""F1 rollback + crash-window + journal integrity tests (real filesystem)."""
from __future__ import annotations

import hashlib
import hmac
import json
import shutil
from pathlib import Path

import pytest

from sic_semantic_kernel.approval import (
    ApprovalError,
    ApprovalManager,
    FileConsumptionStore,
)

SECRET = "APPROVAL_SECRET_123"
KW = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}


def _snap(j: Path):
    return {p: (p.read_bytes() if p.exists() else None)
            for p in (j, Path(str(j) + ".head"))}


def _restore(s):
    for p, data in s.items():
        if data is None:
            if p.exists():
                p.unlink()
        else:
            p.write_bytes(data)


def _chain(prev: str, tid: str, ts: float, key: bytes) -> str:
    return hmac.new(key, f"{prev}|{tid}|{ts}".encode(), hashlib.sha256).hexdigest()


class MemAnchor:
    def __init__(self) -> None:
        self.h: str | None = None

    def read(self) -> str | None:
        return self.h

    def advance(self, head: str) -> None:
        self.h = head


def test_f1a_rollback_without_external_anchor_is_documented_limitation(tmp_path):
    """SECURITY.md: local journal+head restore CANNOT be prevented locally."""
    j = tmp_path / "a.jsonl"
    s0 = _snap(j)
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    tok = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok)
    _restore(s0)
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    # Known limitation: without an external monotonic anchor, a rollback of
    # both files is indistinguishable from a fresh journal.
    m2.verify_and_consume("sic_post_task", KW, tok)


def test_f1a_external_anchor_prevents_rollback(tmp_path):
    j = tmp_path / "b.jsonl"
    anchor = MemAnchor()
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    tok_a = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok_a)
    s1 = _snap(j)
    tok_b = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok_b)
    _restore(s1)  # roll back local files; external anchor still holds newer head
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    with pytest.raises(ApprovalError, match="journal failure"):
        m2.verify_and_consume("sic_post_task", KW, tok_b)


def test_f1b_crash_window_journal_ahead_of_head_fails_closed(tmp_path):
    j = tmp_path / "c.jsonl"
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    tok_a = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok_a)
    # Simulate crash after journal append but before head update: append a
    # valid chain line manually, leave .head at the previous value.
    head = json.loads(Path(str(j) + ".head").read_text())["h"]
    tid = "b" * 64
    ts = 1.0
    key = hashlib.sha256(SECRET.encode()).digest()
    h = _chain(head, tid, ts, key)
    with j.open("a") as f:
        f.write(json.dumps({"token_id": tid, "ts": ts, "prev": head, "h": h},
                           sort_keys=True) + "\n")
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    with pytest.raises(ApprovalError, match="journal failure"):
        m2.verify_and_consume("sic_post_task", KW, tok_a)


def test_f1b_reordered_records_fail_closed(tmp_path):
    j = tmp_path / "d.jsonl"
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    t1 = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, t1)
    t2 = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, t2)
    lines = j.read_text().splitlines()
    j.write_text("\n".join([lines[1], lines[0]]) + "\n")
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    with pytest.raises(ApprovalError, match="journal failure"):
        m2.verify_and_consume("sic_post_task", KW, t2)


def test_f1b_copy_journal_and_head_to_new_path_preserves_state(tmp_path):
    j = tmp_path / "e.jsonl"
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    tok = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok)
    j2 = tmp_path / "e2.jsonl"
    shutil.copy(j, j2)
    shutil.copy(str(j) + ".head", str(j2) + ".head")
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j2, key=SECRET))
    with pytest.raises(ApprovalError, match="already consumed"):
        m2.verify_and_consume("sic_post_task", KW, tok)


def test_f1b_symlink_journal_rejected(tmp_path):
    real = tmp_path / "real.jsonl"
    real.write_text("")
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    with pytest.raises(OSError, match="symlink"):
        FileConsumptionStore(link, key=SECRET)


def test_f1b_rotated_secret_cannot_read_old_journal(tmp_path):
    j = tmp_path / "f.jsonl"
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET))
    tok = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok)
    # New secret -> different HMAC key -> old chain invalid -> fail closed.
    m2 = ApprovalManager("ROTATED_SECRET_999", store=FileConsumptionStore(j, key="ROTATED_SECRET_999"))
    with pytest.raises(ApprovalError, match="journal failure"):
        m2.verify_and_consume("sic_post_task", KW, m2.issue("sic_post_task", KW))


def test_f1a_anchor_rolled_back_with_local_files_is_not_protected(tmp_path):
    """Documented: if the attacker can roll back the anchor too, it is bypassed."""
    j = tmp_path / "g.jsonl"
    anchor = MemAnchor()
    before = anchor.h
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    tok = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok)
    _restore(_snap(j))  # note: _snap taken before consume in the real PoC
    # Re-snapshot scenario: build a clean store, consume, restore all three.
    j2 = tmp_path / "h.jsonl"
    a2 = MemAnchor()
    snap_before = _snap(j2)
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j2, key=SECRET, anchor=a2))
    t2 = m2.issue("sic_post_task", KW)
    m2.verify_and_consume("sic_post_task", KW, t2)
    _restore(snap_before)
    a2.h = before  # anchor restored to its old value as well
    m3 = ApprovalManager(SECRET, store=FileConsumptionStore(j2, key=SECRET, anchor=a2))
    # NOT protected: all three were rolled back consistently.
    m3.verify_and_consume("sic_post_task", KW, t2)


class _FailingAnchor(MemAnchor):
    def advance(self, head: str) -> None:
        raise OSError("anchor write failed")


def test_f1a_anchor_advance_failure_fails_closed(tmp_path):
    j = tmp_path / "i.jsonl"
    anchor = _FailingAnchor()
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    tok = m.issue("sic_post_task", KW)
    with pytest.raises(ApprovalError, match="journal failure"):
        m.verify_and_consume("sic_post_task", KW, tok)
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    with pytest.raises(ApprovalError, match="journal failure"):
        m2.verify_and_consume("sic_post_task", KW, m2.issue("sic_post_task", KW))


class _CrashAnchor(MemAnchor):
    def advance(self, head: str) -> None:
        pass  # simulates a crash before the anchor update is applied


def test_f1a_crash_before_anchor_advance_fails_closed(tmp_path):
    j = tmp_path / "j.jsonl"
    anchor = _CrashAnchor()
    m = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    tok = m.issue("sic_post_task", KW)
    m.verify_and_consume("sic_post_task", KW, tok)  # local journal/head updated
    m2 = ApprovalManager(SECRET, store=FileConsumptionStore(j, key=SECRET, anchor=anchor))
    with pytest.raises(ApprovalError, match="journal failure"):
        m2.verify_and_consume("sic_post_task", KW, tok)
