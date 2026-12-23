"""Cross-process, crash-safe budget ledger regression tests."""
from __future__ import annotations

import multiprocessing
import os

import pytest

from sic_semantic_kernel.budget import BudgetError, TxLifecycle
from sic_semantic_kernel.persistent_budget import PersistentBudgetLedger

TEST_KEY = "test-budget-hmac-key-0123456789abcdef"


def _worker(path, limit, n):
    b = PersistentBudgetLedger(journal_path=path, key=TEST_KEY, max_per_tx_base=limit, max_cumulative_base=limit)
    try:
        rid = b.reserve("a", "sic_post_task", limit)
        b.commit(rid)
        return "OK"
    except BudgetError:
        return "DENIED"


def test_reserve_commit_survives_restart(tmp_path):
    j = tmp_path / "ledger.jsonl"
    b = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.commit(rid)
    b2 = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    assert b2.snapshot()["spent_base"] == 1_000_000
    with pytest.raises(BudgetError, match="cumulative"):
        b2.reserve("a", "sic_post_task", 1_000_000)


def test_uncertain_survives_restart_and_blocks_spend(tmp_path):
    j = tmp_path / "ledger.jsonl"
    b = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    rid = b.reserve("a", "sic_post_task", 1_000_000)
    b.mark_uncertain(rid, "sic_post_task", "rpc lost", lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
    b2 = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    s = b2.snapshot()
    assert s["uncertain_exposure_base"] == 1_000_000
    assert len(s["uncertain"]) == 1
    with pytest.raises(BudgetError, match="cumulative"):
        b2.reserve("a", "sic_post_task", 1_000_000)
    # Reconcile as confirmed failure -> exposure consumed, NOT freed (#3)
    b2.resolve_uncertain(rid, commit=False)
    b3 = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    assert b3.snapshot()["uncertain_exposure_base"] == 0
    assert b3.snapshot()["consumed_uncertain_base"] == 1_000_000
    with pytest.raises(BudgetError, match="cumulative"):
        b3.reserve("a", "sic_post_task", 1_000_000)


def test_crash_truncated_line_ignored(tmp_path):
    j = tmp_path / "ledger.jsonl"
    b = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    b.reserve("a", "sic_post_task", 1_000_000)
    with j.open("ab") as f:
        f.write(b'{"kind":"reserve","reservation_id":"ghost"')  # crash mid-write, no newline
    b2 = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    assert b2.snapshot()["reserved_base"] == 1_000_000  # ghost ignored


def test_multiprocess_concurrent_reserve_never_exceeds_cap(tmp_path):
    j = tmp_path / "ledger.jsonl"
    ctx = multiprocessing.get_context("fork") if os.name != "nt" else multiprocessing.get_context("spawn")
    with ctx.Pool(6) as pool:
        rs = pool.starmap(_worker, [(j, 1_000_000, 1)] * 6)
    assert rs.count("OK") == 1 and rs.count("DENIED") == 5
    b = PersistentBudgetLedger(journal_path=j, key=TEST_KEY, max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    assert b.snapshot()["spent_base"] == 1_000_000
