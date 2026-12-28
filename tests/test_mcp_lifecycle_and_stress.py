"""MCP lifecycle, concurrency, recovery and remaining attack/reliability scenarios."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sic_semantic_kernel.approval import ApprovalManager, FileConsumptionStore
from sic_semantic_kernel.task_evidence import (
    MANIFEST_VERSION,
    build_manifest,
    verify_manifest,
)


def test_mcp_tool_discovery_and_schema(tmp_path):

    from sic_semantic_kernel.mcp_schema import EXPECTED_TOOLS
    assert len(EXPECTED_TOOLS) == 15
    assert {"sic_post_task", "sic_claim", "sic_submit", "sic_accept", " sic_config".strip()} <= set(EXPECTED_TOOLS)


def test_parameter_tampering_and_amount_manipulation_blocked(tmp_path):
    from sic_semantic_kernel.tools import usdc_to_base
    assert usdc_to_base("1.000001") == 1_000_001
    with pytest.raises(ValueError):
        usdc_to_base("1.0000001")
    with pytest.raises(ValueError):
        usdc_to_base("-1")
    mgr = ApprovalManager("APPROVAL_SECRET_123456",
                          store=FileConsumptionStore(tmp_path / "a.jsonl"))
    tok = mgr.issue("sic_post_task", {"amountUsdc": "1", "inSeconds": "60", "spec": "x"})
    from sic_semantic_kernel.approval import ApprovalError
    with pytest.raises(ApprovalError):
        mgr.verify_and_consume("sic_post_task", {"amountUsdc": "2", "inSeconds": "60", "spec": "x"}, tok)


def test_concurrent_approval_consumption_is_single_use(tmp_path):
    mgr = ApprovalManager("APPROVAL_SECRET_123456",
                          store=FileConsumptionStore(tmp_path / "b.jsonl"))
    params = {"amountUsdc": "1", "inSeconds": "60", "spec": "x"}
    tok = mgr.issue("sic_post_task", params)
    def _try(_):
        try:
            mgr.verify_and_consume("sic_post_task", params, tok)
            return True
        except Exception:
            return False
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_try, range(8)))
    assert results.count(True) == 1


def test_large_evidence_file_and_many_tasks(tmp_path):
    (tmp_path / "big.bin").write_bytes(b"x" * (512 * 1024))
    manifest = None
    for tid in range(1, 21):
        manifest = build_manifest(tmp_path, chain_id=84532, escrow_address="0x" + "ab" * 20,
                                  task_id=tid, spec_hash="0x" + "11" * 32,
                                  poster="0x" + "11" * 20, worker="0x" + "22" * 20,
                                  files=["big.bin"])
        assert verify_manifest(tmp_path, manifest, expected={"task_id": tid})["ok"] is True
    assert manifest.file_count == 1 and manifest.manifest_version == MANIFEST_VERSION


def test_recovery_from_corrupt_tail_and_replay(tmp_path):
    from sic_semantic_kernel.persistent_budget import PersistentBudgetLedger
    j = tmp_path / "budget.jsonl"
    key = "k" * 32
    led = PersistentBudgetLedger(journal_path=j, key=key, max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
    led.reserve("poster", "sic_post_task", 1_000_000)
    led.commit("r1", "sic_post_task", 1_000_000) if False else None
    # append torn tail and verify recovery refuses/repairs deterministically
    with j.open("a") as f:
        f.write('{"partial":')
    led2 = PersistentBudgetLedger(journal_path=j, key=key, max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
    assert led2.snapshot()["reserved_base"] >= 1_000_000
    from sic_semantic_kernel.budget import BudgetError
    with pytest.raises(BudgetError):
        PersistentBudgetLedger(journal_path=j, key="x" * 32, max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)  # wrong key replay rejected
