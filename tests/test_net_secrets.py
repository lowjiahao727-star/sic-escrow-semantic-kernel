"""P1-7: network protection + no secret leakage in URLs/exceptions/logs."""

from __future__ import annotations

import pytest

from sic_semantic_kernel.network import (
    CHAIN_BASE_MAINNET,
    CHAIN_LOCAL,
    NetworkConfig,
    NetworkConfigError,
    probe_chain_id,
)
from sic_semantic_kernel.security import build_env, redact, rpc_host

SECRET = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
ADDR = "0x" + "1" * 40


def test_mainnet_writes_require_both_opt_ins(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    c = NetworkConfig(rpc_url="https://mainnet.base.org", escrow=ADDR, usdc=ADDR,
                      allow_writes=True, mainnet_opt_in=True, _prober=lambda _u: CHAIN_BASE_MAINNET)
    with pytest.raises(NetworkConfigError, match="SIC_MCP_ALLOW_WRITES"):
        c.validate()


def test_mainnet_read_ok_with_opt_in(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    c = NetworkConfig(rpc_url="https://mainnet.base.org", escrow=ADDR, usdc=ADDR,
                      allow_writes=False, mainnet_opt_in=True, _prober=lambda _u: CHAIN_BASE_MAINNET)
    assert c.validate().network == "base-mainnet"


def test_wrong_chain_id_rejected():
    c = NetworkConfig(rpc_url="http://127.0.0.1:1", escrow=ADDR, usdc=ADDR,
                      _prober=lambda _u: 999999)
    with pytest.raises(NetworkConfigError, match="Unexpected chain id"):
        c.validate()


def test_malformed_urls_rejected():
    for bad in ("not-a-url", "ftp://127.0.0.1", "http://", "://x"):
        with pytest.raises(NetworkConfigError, match="Malformed RPC"):
            NetworkConfig(rpc_url=bad, escrow=ADDR, usdc=ADDR,
                          _prober=lambda _u: CHAIN_LOCAL).validate()


def test_exception_never_contains_secret(monkeypatch):
    # A key in env must not leak into an RPC failure exception.
    monkeypatch.setenv("SIC_PRIVATE_KEY", SECRET)
    with pytest.raises(NetworkConfigError) as e:
        probe_chain_id("http://127.0.0.1:1", timeout=1)
    assert SECRET not in str(e.value)
    assert SECRET[2:] not in str(e.value)


def test_key_not_in_build_env_for_observer():
    env = build_env("http://127.0.0.1:1", ADDR, ADDR, allow_writes=True,
                    private_key=SECRET, role="observer")
    assert "SIC_PRIVATE_KEY" not in env


def test_redaction_of_known_secret_keeps_tx_hash():
    tx = "0x" + "cd" * 32
    out = redact(f"secret={SECRET} tx={tx}", secrets=(SECRET,))
    assert SECRET not in out and "[REDACTED]" in out and tx in out


def test_rpc_host_parses_correctly():
    assert rpc_host("http://localhost.evil.com:8545") == "localhost.evil.com"
    assert rpc_host("http://127.0.0.1:8545") == "127.0.0.1"
