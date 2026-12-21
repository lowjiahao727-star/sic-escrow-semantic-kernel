"""Safety + structure tests for the SIC Semantic Kernel integration."""

import pytest

from sic_semantic_kernel import (
    ALL_TOOLS,
    READ_TOOLS,
    WRITE_TOOLS,
    GuardError,
    SicSemanticKernelPlugin,
    assert_rpc_allowed,
    assert_tool_allowed,
    build_env,
    is_local_rpc,
    redact,
)


def test_tool_sets_complete_and_disjoint():
    assert len(ALL_TOOLS) == 15
    assert not (set(READ_TOOLS) & set(WRITE_TOOLS))
    assert set(ALL_TOOLS) == set(READ_TOOLS) | set(WRITE_TOOLS)


def test_local_rpc_detection():
    for u in ["http://127.0.0.1:18545", "http://localhost:8545", "https://sepolia.base.org"]:
        assert is_local_rpc(u)
    assert not is_local_rpc("https://mainnet.base.org")


def test_mainnet_refused_without_opt_in(monkeypatch, local_addrs):
    monkeypatch.delenv("SIC_MAINNET", raising=False)
    with pytest.raises(GuardError, match="SIC_MAINNET"):
        assert_rpc_allowed("https://mainnet.base.org")
    with pytest.raises(GuardError):
        SicSemanticKernelPlugin(rpc_url="https://mainnet.base.org", **local_addrs)


def test_mainnet_allowed_with_opt_in(monkeypatch, local_addrs):
    monkeypatch.setenv("SIC_MAINNET", "true")
    assert_rpc_allowed("https://mainnet.base.org")
    p = SicSemanticKernelPlugin(rpc_url="https://mainnet.base.org", **local_addrs)
    assert p.escrow.startswith("0x")


def test_local_defaults_readonly(local_addrs):
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", **local_addrs)
    assert p.allow_writes is False


def test_unknown_tool_denied():
    with pytest.raises(GuardError, match="Unknown"):
        assert_tool_allowed("sic_drop_all", allow_writes=True)


def test_write_blocked_readonly():
    with pytest.raises(GuardError, match="write tool"):
        assert_tool_allowed("sic_post_task", allow_writes=False)


def test_env_no_key_readonly(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0xSECRET")
    env = build_env("http://127.0.0.1:18545", "0xE", "0xU", allow_writes=False)
    assert "SIC_PRIVATE_KEY" not in env
    assert env["SIC_MCP_ALLOW_WRITES"] == "false"


def test_two_agents_distinct_keys(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0xENV")
    e1 = build_env("http://127.0.0.1:18545", "0xE", "0xU", allow_writes=True, private_key="0xPOSTER", role="poster")
    e2 = build_env("http://127.0.0.1:18545", "0xE", "0xU", allow_writes=True, private_key="0xWORKER", role="worker")
    assert e1["SIC_PRIVATE_KEY"] == "0xPOSTER"
    assert e2["SIC_PRIVATE_KEY"] == "0xWORKER"
    assert e1["SIC_PRIVATE_KEY"] != e2["SIC_PRIVATE_KEY"]


def test_redact_masks_only_known_secrets(monkeypatch):
    monkeypatch.delenv("SIC_PRIVATE_KEY", raising=False)
    # Public tx hashes must stay readable (a 64-hex value is not auto-masked).
    tx = "0x" + "ab" * 32
    assert redact(f"tx {tx}") == f"tx {tx}"
    # A known secret, passed explicitly, is masked.
    secret = "0x" + "cd" * 32
    assert "[REDACTED]" in redact(f"key {secret}", secrets=(secret,))
    assert redact("status Accepted") == "status Accepted"
