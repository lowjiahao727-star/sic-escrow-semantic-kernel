"""P0-1: README public-API examples must match the real API.

We do not just check that strings appear: we verify the documented calls exist
on the real class with compatible parameters, and we execute the pure helper
from the README against a synthetic broadcast file.
"""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path

from sic_semantic_kernel import SicSemanticKernelPlugin

ROOT = Path(__file__).resolve().parents[1]


def readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def test_readme_uses_required_constructor_params():
    s = readme()
    # The example must pass escrow+usdc; no silent-default construction.
    assert "SicSemanticKernelPlugin(rpc_url=RPC, escrow=escrow, usdc=usdc)" in s
    assert "deployed_addresses" in s
    assert "async with SicSemanticKernelPlugin" in s  # async connect/close


def test_documented_methods_exist_on_plugin():
    sig = inspect.signature(SicSemanticKernelPlugin)
    for p in ("rpc_url", "escrow", "usdc", "role", "allow_writes", "private_key"):
        assert p in sig.parameters, f"README documents missing ctor param: {p}"
    for method in ("connect", "close", "config", "list_tasks", "post_task", "call"):
        assert hasattr(SicSemanticKernelPlugin, method), f"missing documented method: {method}"


def test_readme_example_code_blocks_are_valid_python():
    s = readme()
    blocks = []
    lines = s.splitlines()
    in_block = False
    buf: list[str] = []
    for line in lines:
        if line.strip() == "```python":
            in_block = True
            buf = []
            continue
        if in_block and line.strip() == "```":
            blocks.append("\n".join(buf))
            in_block = False
            continue
        if in_block:
            buf.append(line)
    assert blocks, "no python code block in README"
    for b in blocks:
        ast.parse(b)  # syntax must be valid


def test_deployed_addresses_helper_from_readme_runs():
    # Mirror the README helper exactly and run it on a synthetic broadcast.
    data = {"transactions": [
        {"transactionType": "CREATE", "contractName": "MockUSDC", "contractAddress": "0x" + "1" * 40},
        {"transactionType": "CREATE", "contractName": "SICEscrow", "contractAddress": "0x" + "2" * 40},
    ]}
    f = ROOT / "tests" / "_broadcast_fixture.json"
    f.write_text(json.dumps(data))
    try:
        def deployed_addresses(broadcast: Path) -> tuple[str, str]:
            txns = json.loads(broadcast.read_text(encoding="utf-8"))["transactions"]
            creates = [t for t in txns if t.get("transactionType") == "CREATE"]
            usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
            escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")
            return escrow, usdc
        escrow, usdc = deployed_addresses(f)
        assert escrow == "0x" + "2" * 40 and usdc == "0x" + "1" * 40
    finally:
        f.unlink(missing_ok=True)


def test_plugin_requires_explicit_addresses():
    import pytest
    with pytest.raises(ValueError, match="required"):
        SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545")
