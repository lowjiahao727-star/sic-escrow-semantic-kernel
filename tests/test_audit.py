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
        tx_hashes=tuple("0x" + format(i, "064x") for i in range(1, 5)),
        receipt_statuses=(True, True, True, True),
        expected_steps=4,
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


def test_missing_fee_snapshot_fails():
    with pytest.raises(ValueError, match="missing"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "fee_bps_snapshot": None}))


def test_float_amount_fails():
    with pytest.raises(TypeError, match="integer"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "amount_base": 100.5}))


def test_missing_tx_hashes_fail():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "tx_hashes": (), "receipt_statuses": ()}))
    assert not r.passed
    assert "tx_hash_count_exact" in r.failures and "receipt_count_exact" in r.failures


def test_malformed_tx_hash_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "tx_hashes": ("not-a-hash",) * 4}))
    assert not r.passed and "tx_hashes_well_formed" in r.failures


def test_failed_receipt_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "receipt_statuses": (True, False, True, True)}))
    assert not r.passed and "all_receipts_success" in r.failures


def test_wrong_worker_payout_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "worker_after": 99_000_000, "treasury_after": 500_000}))
    assert not r.passed and "worker_net_matches" in r.failures


def test_wrong_poster_spend_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "poster_after": 9_895_000_000}))
    assert not r.passed and "poster_spent_exact" in r.failures


# --- Round-2: malicious/incomplete data must fail closed ---
def test_expected_steps_bool_rejected():
    with pytest.raises(TypeError):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "expected_steps": True}))


def test_expected_steps_zero_rejected():
    with pytest.raises(ValueError):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "expected_steps": 0}))


def test_three_hashes_for_four_steps_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__,
        "tx_hashes": ("0x" + "01" * 32,) * 3, "receipt_statuses": (True,) * 4}))
    assert not r.passed and "tx_hash_count_exact" in r.failures


def test_five_hashes_for_four_steps_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__,
        "tx_hashes": ("0x" + "01" * 32,) * 5, "receipt_statuses": (True,) * 5}))
    assert not r.passed and "tx_hash_count_exact" in r.failures


def test_duplicate_hash_fails():
    h = "0x" + "01" * 32
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__,
        "tx_hashes": (h, h, h, h), "receipt_statuses": (True,) * 4}))
    assert not r.passed and "tx_hashes_unique" in r.failures


def test_receipt_count_mismatch_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "receipt_statuses": (True,) * 3}))
    assert not r.passed and "receipt_count_exact" in r.failures


def test_negative_amount_rejected():
    with pytest.raises(ValueError, match="negative"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "treasury_after": -1}))


def test_bool_amount_rejected():
    with pytest.raises(TypeError):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "amount_base": True}))


def test_invalid_address_fails():
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "worker": "0xBAD"}))
    assert not r.passed and "addresses_valid" in r.failures


def test_forged_success_status_with_failed_receipt_fails():
    # status Accepted + a failed receipt => must still fail.
    r = audit_settlement(SettlementFacts(**{**facts_100().__dict__, "receipt_statuses": (True, True, False, True)}))
    assert not r.passed and "all_receipts_success" in r.failures


# --- Round-3 strict types ---
def test_bool_task_id_rejected():
    with pytest.raises(TypeError, match="task_id"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "task_id": True}))


def test_string_receipt_rejected():
    with pytest.raises(TypeError, match="bool"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "receipt_statuses": ("true",) * 4}))


def test_int_receipt_rejected():
    with pytest.raises(TypeError, match="bool"):
        audit_settlement(SettlementFacts(**{**facts_100().__dict__, "receipt_statuses": (1, 1, 1, 1)}))


def test_hash_receipt_one_to_one_exact():
    f = facts_100()
    r = audit_settlement(f)
    assert r.passed and len(f.tx_hashes) == len(f.receipt_statuses) == f.expected_steps
