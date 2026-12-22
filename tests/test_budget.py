"""PHASE 4: budget control — integer, atomic, approval-separated."""
from __future__ import annotations

import concurrent.futures

import pytest

from sic_semantic_kernel.budget import BudgetError, BudgetLedger


def test_per_tx_limit():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000)
    with pytest.raises(BudgetError, match="per-transaction"):
        b.reserve("a", "post", 101)


def test_cumulative_limit():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=250)
    r1 = b.reserve("a", "post", 100); b.commit(r1)
    r2 = b.reserve("a", "post", 100); b.commit(r2)
    with pytest.raises(BudgetError, match="cumulative"):
        b.reserve("a", "post", 100)


def test_daily_limit():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000, max_daily_base=150)
    r1 = b.reserve("a", "post", 100); b.commit(r1)
    with pytest.raises(BudgetError, match="daily"):
        b.reserve("a", "post", 60)


def test_approval_separate_control():
    b = BudgetLedger(max_per_tx_base=1000, max_cumulative_base=5000, approval_threshold_base=500)
    with pytest.raises(BudgetError, match="approval"):
        b.reserve("a", "post", 500)
    rid = b.reserve("a", "post", 500, approved=True)
    b.commit(rid)
    assert b.snapshot()["spent_base"] == 500


def test_concurrent_reservations_do_not_exceed_cap():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=150)
    def try_reserve(_):
        try:
            rid = b.reserve("a", "post", 100)
            return rid
        except BudgetError:
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(try_reserve, range(10)))
    assert sum(1 for r in results if r) == 1  # only one reservation fits
    assert b.snapshot()["reserved_base"] == 100


def test_integer_and_release():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000)
    for bad in (True, 1.5, -1, 0):
        with pytest.raises(BudgetError):
            b.reserve("a", "post", bad)
    rid = b.reserve("a", "post", 50)
    b.release(rid)
    assert b.snapshot()["reserved_base"] == 0
    with pytest.raises(BudgetError):
        b.release(rid)


def test_audit_trail_has_amounts_and_decisions():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000)
    b.reserve("agent-1", "sic_post_task", 50)
    s = b.snapshot()
    assert s["decisions"] and s["decisions"][0]["allowed"] is True
    assert s["decisions"][0]["amount_base"] == 50
    assert "private" not in str(s).lower()


def test_uncertain_exposure_counts_against_budget():
    """UNCERTAIN must not free spend capacity (confirmed HIGH regression)."""
    b = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    rid = b.reserve("poster", "sic_post_task", 1_000_000)
    b.mark_uncertain(rid, "sic_post_task", "broadcast lost")
    with pytest.raises(BudgetError, match="cumulative"):
        b.reserve("poster", "sic_post_task", 1_000_000)
    assert b.snapshot()["uncertain_exposure_base"] == 1_000_000


def test_resolve_uncertain_then_budget_available():
    b = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=2_000_000)
    rid = b.reserve("poster", "sic_post_task", 1_000_000)
    b.mark_uncertain(rid, "sic_post_task", "lost")
    b.resolve_uncertain(rid, commit=False)  # confirmed failure -> release
    rid2 = b.reserve("poster", "sic_post_task", 1_000_000)
    assert rid2 and b.snapshot()["uncertain_exposure_base"] == 0
    with pytest.raises(BudgetError):
        b.resolve_uncertain(rid, commit=False)  # duplicate rejected


def test_operation_rate_limit_is_enforced():
    b = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000, max_ops_per_minute=2)
    b.record_operation("a", "sic_cancel")
    b.record_operation("a", "sic_cancel")
    with pytest.raises(BudgetError, match="rate limit"):
        b.record_operation("a", "sic_cancel")
    assert b.snapshot()["decisions"][-1]["allowed"] is False


def test_resolve_uncertain_release_never_frees_cumulative_capacity():
    """Confirmed #3: uncertain release must not permit double-spend."""
    b = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_500_000)
    rid = b.reserve("poster", "sic_post_task", 1_000_000)
    b.mark_uncertain(rid, "sic_post_task", "lost")
    b.resolve_uncertain(rid, commit=False)
    s = b.snapshot()
    assert s["consumed_uncertain_base"] == 1_000_000
    assert s["effective_spent_base"] == 1_000_000
    with pytest.raises(BudgetError, match="cumulative"):
        b.reserve("poster", "sic_post_task", 1_000_000)
