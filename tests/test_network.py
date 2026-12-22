"""P0-1 tests: chain/contract validation, explicit addresses, no silent mainnet."""

import pytest

from sic_semantic_kernel.network import (
    CHAIN_BASE_MAINNET,
    CHAIN_BASE_SEPOLIA,
    CHAIN_LOCAL,
    KNOWN_BASE_MAINNET_ESCROW,
    NetworkConfig,
    NetworkConfigError,
    probe_chain_id,
)

LOCAL_ESCROW = "0x1111111111111111111111111111111111111111"
LOCAL_USDC = "0x2222222222222222222222222222222222222222"


def cfg(chain: int, **kw):
    return NetworkConfig(
        rpc_url="http://127.0.0.1:18545",
        escrow=kw.get("escrow", LOCAL_ESCROW),
        usdc=kw.get("usdc", LOCAL_USDC),
        allow_writes=kw.get("allow_writes", False),
        mainnet_opt_in=kw.get("mainnet_opt_in", False),
        _prober=lambda _u: chain,
    )


def test_local_chain_ok():
    info = cfg(CHAIN_LOCAL).validate()
    assert info.chain_id == CHAIN_LOCAL and info.network == "local-anvil"
    assert info.escrow == LOCAL_ESCROW


def test_sepolia_ok():
    info = cfg(CHAIN_BASE_SEPOLIA, mainnet_opt_in=False).validate()
    assert info.network == "base-sepolia"


def test_unexpected_chain_rejected():
    with pytest.raises(NetworkConfigError, match="Unexpected chain id"):
        cfg(999999).validate()


def test_mainnet_requires_opt_in():
    with pytest.raises(NetworkConfigError, match="SIC_MAINNET"):
        cfg(CHAIN_BASE_MAINNET).validate()
    info = cfg(CHAIN_BASE_MAINNET, mainnet_opt_in=True).validate()
    assert info.network == "base-mainnet"


def test_mainnet_writes_need_separate_opt_in(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    with pytest.raises(NetworkConfigError, match="SIC_MCP_ALLOW_WRITES"):
        cfg(CHAIN_BASE_MAINNET, mainnet_opt_in=True, allow_writes=True).validate()


def test_mainnet_address_on_local_chain_rejected():
    with pytest.raises(NetworkConfigError, match="local Anvil"):
        cfg(CHAIN_LOCAL, escrow=KNOWN_BASE_MAINNET_ESCROW).validate()


def test_missing_or_malformed_address_rejected():
    with pytest.raises(NetworkConfigError, match="escrow"):
        cfg(CHAIN_LOCAL, escrow=None).validate()
    with pytest.raises(NetworkConfigError, match="usdc"):
        cfg(CHAIN_LOCAL, usdc="not-an-address").validate()


def test_localhost_proxy_url_rejected_without_opt_in():
    c = NetworkConfig(rpc_url="http://localhost.evil.com", escrow=LOCAL_ESCROW,
                      usdc=LOCAL_USDC, mainnet_opt_in=False,
                      _prober=lambda _u: CHAIN_LOCAL)
    with pytest.raises(NetworkConfigError, match="Non-local RPC"):
        c.validate()


def test_malformed_url_rejected():
    c = NetworkConfig(rpc_url="not-a-url", escrow=LOCAL_ESCROW, usdc=LOCAL_USDC,
                      _prober=lambda _u: CHAIN_LOCAL)
    with pytest.raises(NetworkConfigError, match="Malformed RPC"):
        c.validate()


def test_real_probe_chain_id_of_unreachable_host_raises():
    with pytest.raises(NetworkConfigError):
        probe_chain_id("http://127.0.0.1:1", timeout=1)


def test_client_requires_explicit_addresses():
    from sic_semantic_kernel.client import SicMcpClient
    with pytest.raises(RuntimeError, match="required"):
        SicMcpClient(rpc_url="http://127.0.0.1:18545")


def test_no_silent_mainnet_default_in_client():
    from sic_semantic_kernel.client import SicMcpClient
    from sic_semantic_kernel.network import KNOWN_BASE_MAINNET_ESCROW
    c = SicMcpClient(rpc_url="http://127.0.0.1:18545", escrow="0x" + "1" * 40, usdc="0x" + "2" * 40)
    assert c.escrow != KNOWN_BASE_MAINNET_ESCROW
