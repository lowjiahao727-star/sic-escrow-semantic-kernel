"""Framework-agnostic guardrails kernel tests."""
from __future__ import annotations

import pytest

import sic_guardrails as g


def test_guard_tool_call_read_allowed_write_denied():
    assert g.guard_tool_call("observer", "sic_config", {}).allowed
    with pytest.raises(g.GuardError):
        g.guard_tool_call("observer", "sic_post_task", {"amountUsdc": "1"})
    assert g.guard_tool_call("poster", "sic_post_task", {},
                             policy=g.GuardPolicy(allow_writes=True, has_key=True)).allowed
    with pytest.raises(g.GuardError):
        g.guard_tool_call("poster", "sic_post_task", {},
                          policy=g.GuardPolicy(allow_writes=False, has_key=True))


def test_guard_tool_call_budget_reservation_and_approval():
    led = g.BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=2_000_000)
    dec = g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1"},
                            policy=g.GuardPolicy(allow_writes=True, has_key=True, budget=led))
    assert dec.reservation is not None
    led.commit(dec.reservation)
    assert led.snapshot()["spent_base"] == 1_000_000
    with pytest.raises(g.BudgetError) if hasattr(g, "BudgetError") else pytest.raises(RuntimeError):
        g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "2"},
                          policy=g.GuardPolicy(allow_writes=True, has_key=True, budget=led))


def test_verify_settlement_requires_status_logs_and_escrow():
    tx = "0x" + "ab" * 32
    escrow = "0x" + "11" * 20
    from sic_guardrails.keccak import event_topic
    topic = event_topic("TaskAccepted(uint256,address,uint256,uint256)")
    good = {"transactionHash": tx, "status": "0x1", "to": escrow,
            "logs": [{"address": escrow, "topics": [topic]}]}
    r = g.verify_settlement({tx: good}, expected={"tx_hash": tx, "escrow": escrow})
    assert r.ok
    assert not g.verify_settlement({tx: {**good, "status": "0x0"}},
                                   expected={"tx_hash": tx, "escrow": escrow}).ok
    assert not g.verify_settlement({tx: {**good, "to": "0x" + "22" * 20}},
                                   expected={"tx_hash": tx, "escrow": escrow}).ok
    assert not g.verify_settlement({}, expected={"tx_hash": tx, "escrow": escrow}).ok


def test_thin_adapters_present_and_guarded():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    mcp = root / "adapters/claude-cursor/.mcp.json"
    assert mcp.exists()
    cfg = __import__("json").loads(mcp.read_text())
    assert set(cfg["mcpServers"]) == {"sic-poster", "sic-worker"}
    for s in cfg["mcpServers"].values():
        assert s["env"]["SIC_MCP_ALLOW_WRITES"] == "false"
        assert s["env"]["SIC_MAINNET"] == "true"

    ad = root / "adapters/elizaos/plugin-sic-escrow-guardrails.py"
    spec = importlib.util.spec_from_file_location("eliza_sic_adapter", ad)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    acts = mod.build_actions()
    assert len(acts) == 15
    post = next(a for a in acts if a["name"] == "sic_post_task")
    assert post["handler"]({"amountUsdc": "1"})["ok"] is False
