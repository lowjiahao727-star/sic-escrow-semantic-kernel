"""P3-9 tests: independent settlement reconciliation with integer fee math."""

import pytest

from sic_semantic_kernel.audit import (
    SettlementFacts,
    audit_settlement,
    audit_to_dict,
    audit_to_markdown,
)

POSTER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"


def facts_100():
    # 100 USDC, 50 bps -> fee 0.5 USDC, worker net 99.5 USDC.
    return SettlementFacts(
        task_id=1, poster=POSTER, worker=WORKER,
        amount_base=100_000_000, fee_bps_snapshot=50, status_name="Accepted",
        poster_before=10_000_000_000, poster_after=9_900_000_000,
        worker_before=0, worker_after=99_500_000,
        treasury_before=0, treasury_after=500_000,
        escrow_before=100_000_000, escrow_after=0,
        tx_hashes=("0x" + "ab" * 32,),
    )


def test_100_usdc_settlement_passes():
    r = audit_settlement(facts_100())
    assert r.passed, r.failures
    assert r.expected_fee == 500_000
    assert r.expected_worker_net == 99_500_000
    assert all(r.checks.values())


def test_non_divisible_amount_uses_floor():
    f = facts_100()
    # 1 USDC, 33 bps -> fee floor(1_000_000*33/10000)=3300, net 996700
    f = SettlementFacts(**{**f.__dict__, "amount_base": 1_000_000, "fee_bps_snapshot": 33,
        "poster_before": 1_000_000, "poster_after": 0,
        "worker_before": 0, "worker_after": 996_700,
        "treasury_before": 0, "treasury_after": 3_300,
        "escrow_before": 1_000_000, "escrow_after": 0})
    r = audit_settlement(f)
    assert r.passed, r.failures
    assert r.expected_fee == 3_300 and r.expected_worker_net == 996_700


def test_wrong_fee_fails():
    f = facts_100()
    f = SettlementFacts(**{**f.__dict__, "treasury_after": 400_000, "worker_after": 99_500_000})
    r = audit_settlement(f)
    assert not r.passed
    assert "fee_matches_protocol" in r.failures or "value_conserved" in r.failures


def test_wrong_status_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "status_name": "Submitted"}))
    assert not r.passed and "status_accepted" in r.failures


def test_escrow_not_drained_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "escrow_after": 1}))
    assert not r.passed and "escrow_drained" in r.failures


def test_same_parties_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "worker": POSTER}))
    assert not r.passed and "parties_distinct" in r.failures


def test_fee_bps_out_of_range_raises():
    with pytest.raises(ValueError, match="fee bps"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "fee_bps_snapshot": 100}))


def test_reports_are_complete():
    r = audit_settlement(facts_100())
    d = audit_to_dict(facts_100(), r)
    assert d["result"]["passed"] is True
    md = audit_to_markdown(facts_100(), r)
    assert "Settlement audit" in md and "PASS" in md
