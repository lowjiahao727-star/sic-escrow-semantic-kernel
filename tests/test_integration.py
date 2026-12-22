"""Integration-path tests: guard -> call -> to_text -> redact, with a mock MCP."""

import asyncio

import pytest

from sic_semantic_kernel import (
    GuardError,
    SicSemanticKernelPlugin,
    assert_rpc_allowed,
    is_local_rpc,
)
from sic_semantic_kernel.tools import to_text


class FakeText:
    def __init__(self, text): self.text = text


def test_url_bypass_cases_are_not_local():
    for evil in ["http://localhost.evil.com", "https://anvil.evil.com",
                 "https://notsepolia.attacker.io", "http://127.0.0.1.evil.com"]:
        assert not is_local_rpc(evil), evil
    for good in ["http://127.0.0.1:18545", "http://localhost:8545",
                 "https://sepolia.base.org", "https://xxx.sepolia.base.org"]:
        assert is_local_rpc(good), good


def test_url_bypass_rejected_by_gate(monkeypatch):
    monkeypatch.delenv("SIC_MAINNET", raising=False)
    with pytest.raises(GuardError, match="SIC_MAINNET"):
        assert_rpc_allowed("http://localhost.evil.com")


def test_to_text_keeps_tx_hash_and_redacts_secret():
    tx = "0x" + "ab" * 32
    key = "0x" + "cd" * 32
    out = to_text([FakeText(f"tx {tx}")], secrets=(key,))
    assert tx in out            # public hash stays
    assert key not in out


def test_call_path_read_only_blocks_write_without_connect(local_addrs):
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", **local_addrs)
    from sic_semantic_kernel.client import FrozenSecurityConfig
    p._client._frozen = FrozenSecurityConfig(role="observer", allow_writes=False,
        has_key=False, chain_id=31337, network="local-anvil")
    p._client._chain_prober = lambda _u: 31337
    with pytest.raises(GuardError, match="cannot perform write"):
        asyncio.run(p.call("sic_post_task"))


def test_call_path_unknown_tool_denied(local_addrs):
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", allow_writes=True, **local_addrs)
    from sic_semantic_kernel.client import FrozenSecurityConfig
    p._client._frozen = FrozenSecurityConfig(role="poster", allow_writes=True, has_key=True,
                                            chain_id=31337, network="local-anvil")
    p._client._chain_prober = lambda _u: 31337
    with pytest.raises(GuardError, match="Unknown"):
        asyncio.run(p.call("sic_drop_all"))


def test_register_with_kernel_asserts_connected(local_addrs):
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545", **local_addrs)
    with pytest.raises(RuntimeError, match="Not connected"):
        p.register_with_kernel()
