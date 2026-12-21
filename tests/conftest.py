"""Shared test fixtures.

Tests construct plugins with explicit local addresses so no real/mainnet
contract address is ever used implicitly. A fake chain-id prober keeps unit
tests offline; integration tests that need a real Anvil use their own flow.
"""
import pytest

LOCAL_ESCROW = "0x1111111111111111111111111111111111111111"
LOCAL_USDC = "0x2222222222222222222222222222222222222222"


@pytest.fixture
def local_addrs():
    return {"escrow": LOCAL_ESCROW, "usdc": LOCAL_USDC}
