"""Negative tests proving the thin adapters are real guardrails, not placeholders."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from sic_guardrails import GuardError, GuardPolicy, PersistentBudgetLedger

ROOT = Path(__file__).resolve().parents[1]


def _eliza():
    spec = importlib.util.spec_from_file_location(
        "eliza_sic_adapter", ROOT / "adapters/elizaos/plugin-sic-escrow-guardrails.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_elizaos_readonly_denies_write(monkeypatch):
    mod = _eliza()
    monkeypatch.setattr(mod, "call_mcp_tool", lambda *a, **k: {"status": "ok"})
    acts = {a["name"]: a for a in mod.build_actions()}
    assert len(acts) == 15
    assert acts["sic_config"]["handler"]({})["ok"] is True
    r = acts["sic_post_task"]["handler"]({"amountUsdc": "1"})
    assert r["ok"] is False and "allow_writes" in r["error"]


def test_elizaos_mainnet_denied_without_opt_in():
    mod = _eliza()
    with pytest.raises(GuardError, match="Live network RPC refused"):
        mod.build_actions(rpc_url="https://mainnet.base.org", mainnet_authorized=False)


def test_elizaos_spend_cap(monkeypatch, tmp_path):
    led = PersistentBudgetLedger(journal_path=tmp_path / "j.jsonl", key="k" * 40,
                                 allow_unkeyed=False, max_per_tx_base=1_000_000,
                                 max_cumulative_base=1_000_000)
    pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
    mod = _eliza()
    monkeypatch.setattr(mod, "call_mcp_tool", lambda *a, **k: {"status": "ok"})
    acts = {a["name"]: a for a in mod.build_actions(policy=pol)}
    assert acts["sic_post_task"]["handler"]({"amountUsdc": "1"})["ok"] is True
    r = acts["sic_post_task"]["handler"]({"amountUsdc": "2"})
    assert r["ok"] is False
    # descriptor-only calls release the reservation: no budget leak
    assert led.snapshot()["reserved_base"] == 0
    assert acts["sic_post_task"]["handler"]({"amountUsdc": "1"})["ok"] is True


def test_claude_cursor_demo_exists():
    root = ROOT / "adapters/claude-cursor"
    assert (root / ".mcp.json").exists()
    assert (root / "demo.sh").exists()
    assert "demo_stdio.py" in (root / "demo.sh").read_text()
    assert (root / "demo_stdio.py").exists()


def _adapter(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_langchain_readonly_mainnet_and_spend_cap(monkeypatch, tmp_path):
    mod = _adapter("adapters/langchain/langchain_sic_tools.py", "lc_sic")
    monkeypatch.setattr(mod, "call_mcp_tool", lambda *a, **k: {"status": "ok"})
    tools = {t["name"]: t for t in mod.build_langchain_tools()}
    assert len(tools) == 15
    assert tools["sic_config"]["func"]()["ok"] is True
    r = tools["sic_post_task"]["func"](amountUsdc="1")
    assert r["ok"] is False and "allow_writes" in r["error"]
    with pytest.raises(GuardError, match="Live network RPC refused"):
        mod.build_langchain_tools(rpc_url="https://mainnet.base.org")
    led = PersistentBudgetLedger(journal_path=tmp_path / "lc.jsonl", key="k" * 40,
                                 allow_unkeyed=False, max_per_tx_base=1_000_000,
                                 max_cumulative_base=1_000_000)
    pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
    capped = {t["name"]: t for t in mod.build_langchain_tools(policy=pol)}
    assert capped["sic_post_task"]["func"](amountUsdc="1")["ok"] is True
    assert capped["sic_post_task"]["func"](amountUsdc="2")["ok"] is False
    # descriptor-only calls release the reservation: no budget leak
    assert led.snapshot()["reserved_base"] == 0
    assert capped["sic_post_task"]["func"](amountUsdc="1")["ok"] is True


def test_crewai_readonly_mainnet_and_spend_cap(monkeypatch, tmp_path):
    mod = _adapter("adapters/crewai/crewai_sic_tools.py", "crew_sic")
    monkeypatch.setattr(mod, "call_mcp_tool", lambda *a, **k: {"status": "ok"})
    tools = {t["name"]: t for t in mod.build_crewai_tools()}
    assert len(tools) == 15
    assert tools["sic_config"]["func"]()["ok"] is True
    r = tools["sic_post_task"]["func"](amountUsdc="1")
    assert r["ok"] is False and "allow_writes" in r["error"]
    with pytest.raises(GuardError, match="Live network RPC refused"):
        mod.build_crewai_tools(rpc_url="https://mainnet.base.org")
    led = PersistentBudgetLedger(journal_path=tmp_path / "cr.jsonl", key="k" * 40,
                                 allow_unkeyed=False, max_per_tx_base=1_000_000,
                                 max_cumulative_base=1_000_000)
    pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
    capped = {t["name"]: t for t in mod.build_crewai_tools(policy=pol)}
    assert capped["sic_post_task"]["func"](amountUsdc="1")["ok"] is True
    assert capped["sic_post_task"]["func"](amountUsdc="2")["ok"] is False
    # descriptor-only calls release the reservation: no budget leak
    assert led.snapshot()["reserved_base"] == 0
    assert capped["sic_post_task"]["func"](amountUsdc="1")["ok"] is True


def test_guarded_mcp_launcher_and_openclaw_config():
    root = ROOT / "npm/sic-guardrails-mcp"
    pkg = json.loads((root / "package.json").read_text())
    assert pkg["name"] == "sic-guardrails-mcp"
    assert pkg["bin"]["sic-guardrails-mcp"] == "./bin/sic-guardrails-mcp.js"
    launcher = (root / "bin/sic-guardrails-mcp.js").read_text()
    assert "sic_guardrails_mcp" in launcher
    assert len(launcher.splitlines()) < 100
    oc = json.loads((ROOT / "adapters/openclaw/.mcp.json").read_text())
    assert set(oc["mcpServers"]) == {"sic-guarded-poster", "sic-guarded-worker"}
    for s in oc["mcpServers"].values():
        assert "sic-guardrails-mcp" in s["args"]
        assert s["env"]["SIC_MCP_ALLOW_WRITES"] == "false"


def test_npm_release_surface_is_one_command_and_mcp_native():
    root = ROOT / "npm/sic-guardrails-mcp"
    pkg = json.loads((root / "package.json").read_text())
    readme = (root / "README.md").read_text()

    assert pkg["version"] == "0.2.4"
    assert "sic-guardrails-mcp" not in pkg.get("dependencies", {})
    assert "verify" in pkg["scripts"]
    assert "examples/compatibility.md" in pkg["files"]
    assert "LICENSE" in pkg["files"]
    assert "npx -y sic-guardrails-mcp@0.2.4" in readme
    assert "SIC_GUARDRAILS_AUTO_INSTALL=0" in readme
    assert "MCP-native" in readme
