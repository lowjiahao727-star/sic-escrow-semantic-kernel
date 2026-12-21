"""C08: verify-all.sh must pin upstream, use local Anvil, and never write mainnet."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_verify_script_safety_and_steps():
    s = (ROOT / "scripts/verify-all.sh").read_text(encoding="utf-8")
    for needle in [
        "SIC_REF", "git clone", "anvil", "chain-id", "eth_chainId",
        "forge script", "pytest tests/", "audit_demo.py --execute",
        "VERIFY_ALL_PASS", "unset SIC_MAINNET",
    ]:
        assert needle in s, f"verify-all.sh missing: {needle}"
    assert "unset SIC_MAINNET" in s
    assert "--network mainnet" not in s
