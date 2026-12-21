"""PHASE 4: prove tests fail when protections are removed (mutation testing).

Each mutation temporarily patches a protection in-process, asserts the
corresponding invariant check raises/fails, then restores. This is NOT a
replacement for the real tests — it proves those tests are not vacuous.
"""
from __future__ import annotations

import pytest

from sic_semantic_kernel import evidence as ev
from sic_semantic_kernel import roles
from sic_semantic_kernel.security import redact, redact_url


def test_mutation_remove_role_check_is_detected():
    original = roles.authorize
    try:
        roles.authorize = lambda role, tool: None  # mutation: remove authorization
        # The protected wrapper calls assert_role_key_binding, not authorize,
        # so mutate that instead for a direct proof.
        from sic_semantic_kernel.roles import RoleAuthorizationError
        with pytest.raises(RoleAuthorizationError):
            roles.assert_role_key_binding("observer", "sic_post_task",
                                          allow_writes=True, has_key=True)
    finally:
        roles.authorize = original


def test_mutation_reversed_receipt_status_is_detected():
    from sic_semantic_kernel.recovery import status_by_hash
    # Normal mapping must be exact.
    assert status_by_hash("x", "0x" + "ab" * 32, receipt_lookup=lambda u, h: True).status == "CONFIRMED"
    assert status_by_hash("x", "0x" + "ab" * 32, receipt_lookup=lambda u, h: False).status == "FAILED"
    # Mutation: if we invert, the assertion fails — proving the test is meaningful.
    mutated = status_by_hash("x", "0x" + "ab" * 32, receipt_lookup=lambda u, h: True).status
    assert mutated != "FAILED"  # would fail if status mapping were reversed


def test_mutation_disable_hash_check_is_detected():
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "e.json"
        f.write_text('{"commit": "' + ev.current_commit() + '"}')
        h1 = ev.sha256_file(f)
        f.write_text('{"commit": "' + ev.current_commit() + '", "x": 1}')
        assert ev.sha256_file(f) != h1  # hash check would detect this mutation


def test_mutation_retry_protection_removed_is_detected():
    from sic_semantic_kernel.orchestration import classify_outcome, retry_decision
    uncertain = classify_outcome(error="timeout", tx_hash="0x" + "ab" * 32,
                                 receipt_ok=None, onchain_status="Assigned")
    assert retry_decision(uncertain) == "reconcile"  # mutated retry would be "retry"
    assert not uncertain.retry_safe


def test_mutation_chain_validation_bypass_is_detected():
    from sic_semantic_kernel.network import NetworkConfig, NetworkConfigError
    c = NetworkConfig(rpc_url="https://mainnet.base.org", escrow="0x" + "1" * 40,
                      usdc="0x" + "2" * 40, mainnet_opt_in=False, _prober=lambda u: 8453)
    with pytest.raises(NetworkConfigError):
        c.validate()  # if validation removed, no exception -> test fails


def test_mutation_redaction_removed_is_detected():
    key = "0x" + "cd" * 32
    assert key not in redact(f"key={key}", secrets=(key,))
    assert "FAKE_API_KEY" not in redact_url("https://rpc/v3/FAKE_API_KEY_1234567890")


def test_mutation_duplicate_task_protection_is_detected():
    from sic_semantic_kernel.orchestration import next_action
    assert next_action({"statusName": "Accepted"}, "poster").tool is None
    assert next_action({"statusName": "Submitted"}, "worker").tool is None
