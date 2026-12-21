"""Safety tests: read-only default, mainnet gate, no key leakage."""

import os
import pytest

from src.sic_semantic_kernel import (
    SicSemanticKernelPlugin,
    READ_TOOLS,
    WRITE_TOOLS,
    ALL_TOOLS,
)


def test_tool_sets_are_complete_and_disjoint():
    assert len(ALL_TOOLS) == 15
    assert not (set(READ_TOOLS) & set(WRITE_TOOLS))
    assert set(ALL_TOOLS) == set(READ_TOOLS) | set(WRITE_TOOLS)


def test_mainnet_refused_without_opt_in(monkeypatch):
    monkeypatch.delenv("SIC_MAINNET", raising=False)
    with pytest.raises(ValueError, match="SIC_MAINNET"):
        SicSemanticKernelPlugin(rpc_url="https://mainnet.base.org")


def test_mainnet_allowed_with_opt_in(monkeypatch):
    monkeypatch.setenv("SIC_MAINNET", "true")
    p = SicSemanticKernelPlugin(rpc_url="https://mainnet.base.org")
    assert p.escrow.startswith("0x")


def test_local_anvil_allowed_by_default():
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545")
    assert p.allow_writes is False


def test_write_blocked_when_not_enabled():
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545")
    with pytest.raises(PermissionError, match="write tool"):
        import asyncio
        asyncio.run(p.call("sic_post_task"))


def test_env_never_includes_key_when_writes_disabled(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0xSECRET")
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545")
    env = p._env()
    assert "SIC_PRIVATE_KEY" not in env
    assert env["SIC_MCP_ALLOW_WRITES"] == "false"


def test_env_forwards_key_only_when_writes_enabled(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0xSECRET")
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", allow_writes=True)
    env = p._env()
    assert env["SIC_PRIVATE_KEY"] == "0xSECRET"
    assert env["SIC_MCP_ALLOW_WRITES"] == "true"


def test_instance_key_isolated_from_environment(monkeypatch):
    """Two SK plugin instances must keep distinct signer keys (two agents)."""
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0xENVKEY")
    p1 = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", allow_writes=True,
                                 private_key="0xPOSTERKEY")
    p2 = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", allow_writes=True,
                                 private_key="0xWORKERKEY")
    assert p1._env()["SIC_PRIVATE_KEY"] == "0xPOSTERKEY"
    assert p2._env()["SIC_PRIVATE_KEY"] == "0xWORKERKEY"
    assert p1._env()["SIC_PRIVATE_KEY"] != p2._env()["SIC_PRIVATE_KEY"]


def test_instance_key_forwarded_only_when_writes_enabled(monkeypatch):
    monkeypatch.delenv("SIC_PRIVATE_KEY", raising=False)
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", private_key="0xSECRET")
    assert "SIC_PRIVATE_KEY" not in p._env()
