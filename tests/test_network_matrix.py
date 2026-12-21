"""Round-2 P1: explicit network mode separation (local / sepolia / mainnet)."""

import pytest

from sic_semantic_kernel.network import (
    CHAIN_BASE_MAINNET,
    CHAIN_BASE_SEPOLIA,
    CHAIN_LOCAL,
    CHAIN_LOCAL_LEGACY,
    NetworkConfig,
    NetworkConfigError,
)

ADDR = "0x" + "1" * 40


def cfg(chain, url, *, writes=False, mainnet=False, escrow=ADDR, usdc=ADDR):
    return NetworkConfig(rpc_url=url, escrow=escrow, usdc=usdc, allow_writes=writes,
                         mainnet_opt_in=mainnet, _prober=lambda _u: chain)


def test_local_anvil_no_mainnet_switch():
    info = cfg(CHAIN_LOCAL, "http://127.0.0.1:18545").validate()
    assert info.network == "local-anvil"


def test_local_legacy_supported():
    assert cfg(CHAIN_LOCAL_LEGACY, "http://127.0.0.1:18545").validate().network == "local-anvil-legacy"


def test_sepolia_uses_own_chain_id_without_mainnet_switch():
    # Sepolia is a testnet: no SIC_MAINNET needed.
    info = cfg(CHAIN_BASE_SEPOLIA, "https://sepolia.base.org").validate()
    assert info.network == "base-sepolia"


def test_mainnet_read_requires_opt_in():
    with pytest.raises(NetworkConfigError, match="SIC_MAINNET"):
        cfg(CHAIN_BASE_MAINNET, "https://mainnet.base.org").validate()


def test_mainnet_write_requires_separate_write_opt_in(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    with pytest.raises(NetworkConfigError, match="SIC_MCP_ALLOW_WRITES"):
        cfg(CHAIN_BASE_MAINNET, "https://mainnet.base.org", writes=True, mainnet=True).validate()


def test_unexpected_chain_id_rejected():
    with pytest.raises(NetworkConfigError, match="Unexpected chain id"):
        cfg(1, "http://127.0.0.1:18545").validate()  # Ethereum mainnet id


def test_contract_address_missing_or_malformed_rejected():
    with pytest.raises(NetworkConfigError, match="escrow"):
        cfg(CHAIN_LOCAL, "http://127.0.0.1:18545", escrow="").validate()
    with pytest.raises(NetworkConfigError, match="usdc"):
        cfg(CHAIN_LOCAL, "http://127.0.0.1:18545", usdc="0xBAD").validate()


def test_mainnet_address_on_local_rejected():
    from sic_semantic_kernel.network import KNOWN_BASE_MAINNET_ESCROW
    with pytest.raises(NetworkConfigError, match="local Anvil"):
        cfg(CHAIN_LOCAL, "http://127.0.0.1:18545", escrow=KNOWN_BASE_MAINNET_ESCROW).validate()


def test_no_url_string_guessing():
    # A URL containing "sepolia" but probing mainnet chain must be rejected.
    with pytest.raises(NetworkConfigError, match="8453"):
        cfg(CHAIN_BASE_MAINNET, "https://sepolia.base.org").validate()
