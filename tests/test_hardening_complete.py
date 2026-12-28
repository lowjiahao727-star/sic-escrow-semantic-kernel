"""Remaining hardening modules: audit on money path, approval report, dispute preview, unified adapters."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sic_semantic_kernel.approval_report import build_approval_report
from sic_semantic_kernel.dispute_preview import (
    preview_all_ratios,
    preview_dispute_settlement,
)
from sic_semantic_kernel.hash_audit import HashChainedAuditLog
from sic_semantic_kernel.unified import (
    UnifiedSicClient,
    UnifiedSicError,
    as_langgraph_tools,
    as_openai_agents_tools,
    as_vercel_ai_tools,
)

ESCROW = "0x" + "ab" * 20
USDC = "0x" + "cd" * 20


def test_approval_report_binds_params_and_formats_all_fields():
    params = {"amountUsdc": "2", "inSeconds": "86400", "spec": "work"}
    r = build_approval_report("sic_post_task", params, chain_id=8453,
                              escrow=ESCROW, usdc=USDC, network="base-mainnet")
    assert r["amount_base"] == 2_000_000
    assert r["budget_impact"]["delta_usdc"] == "-2.000000"
    assert r["chain_id"] == 8453 and r["escrow_address"] == ESCROW
    assert "BASE MAINNET" in " ".join(r["risk_flags"])
    assert "Task ID" in r["formatted"] and "Escrow" in r["formatted"]
    r2 = build_approval_report("sic_post_task", {**params, "amountUsdc": "3"},
                               chain_id=8453, escrow=ESCROW, usdc=USDC)
    assert r2["approval_digest"] != r["approval_digest"]


def test_dispute_preview_never_broadcasts_and_conserves_value():
    task = {"id": 1, "poster": "0x" + "11" * 20, "worker": "0x" + "22" * 20,
            "amount": 1_000_000, "feeBpsSnapshot": 50, "statusName": "Disputed"}
    out = preview_all_ratios(task, evidence_status={"verified": True})
    assert out["dry_run"] is True and out["broadcast"] is False
    p0, p50, p100 = (out["previews"][k] for k in ("0", "5000", "10000"))
    assert p0["worker_payout_base"] == 0 and p0["poster_refund_base"] == 1_000_000
    assert p50["worker_payout_base"] == 497_500 and p50["poster_refund_base"] == 497_500
    assert p100["worker_payout_base"] == 995_000 and p100["poster_refund_base"] == 0
    assert all(p["conserved"] and p["broadcast"] is False for p in (p0, p50, p100))
    assert p0["terminal_status"] == "Refunded" and p100["terminal_status"] == "Accepted"
    with pytest.raises(ValueError):
        preview_dispute_settlement(task, 10_001)


def test_unified_error_format_and_adapter_surface():
    assert UnifiedSicError("blocked", tool="sic_accept").to_dict() == {
        "ok": False, "error": "blocked", "tool": "sic_accept", "code": "SIC_ERROR"}
    class FakeClient:
        pass
    u = UnifiedSicClient(FakeClient())
    lg = as_langgraph_tools(u)
    oa = as_openai_agents_tools(u)
    va = as_vercel_ai_tools(u)
    assert len(lg) == 15 and len(oa) == 15 and len(va) == 15
    assert set(va) == {t["name"] for t in lg}


def test_audit_chain_wired_into_money_path(tmp_path, monkeypatch):
    import tests.test_final_hardening as fh
    from sic_semantic_kernel.pre_settlement import offline_task_reader
    from sic_semantic_kernel.tools import call_tool

    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("SIC_AUDIT_LOG", str(log))
    c = fh.make()
    c._task_reader = offline_task_reader()
    r = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert r.error is None
    rep = HashChainedAuditLog(log).verify()
    assert rep["ok"] is True and rep["count"] == 2
    entries = [json.loads(x) for x in log.read_text().splitlines()]
    assert entries[0]["body"]["action"] == "request"
    assert entries[1]["body"]["action"] == "result"
    # Tampered audit chain blocks further money operations
    lines = log.read_text().splitlines()
    bad = json.loads(lines[1]); bad["body"]["tool"] = "sic_cancel"
    log.write_text("\n".join([lines[0], json.dumps(bad, sort_keys=True)]) + "\n")
    r2 = asyncio.run(call_tool(c, "sic_post_task", amountUsdc="1", inSeconds="60", spec="x"))
    assert r2.error and "audit chain integrity failure" in r2.error
    assert len(c._mcp.calls) == 1
