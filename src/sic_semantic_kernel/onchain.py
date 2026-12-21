"""Read-only chain helpers for settlement evidence (no signing, no mainnet).

Uses raw JSON-RPC eth_call to read ERC-20 balances and receipt status. Pure
reads; never constructs or sends a transaction.
"""

from __future__ import annotations

import json
import urllib.request

_BALANCE_OF_SELECTOR = "0x70a08231"  # balanceOf(address)


def _call(rpc_url: str, method: str, params: list, timeout: float = 10.0):
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read()).get("result")


def chain_id(rpc_url: str) -> int:
    raw = _call(rpc_url, "eth_chainId", [])
    return int(raw, 16)


def usdc_balance(rpc_url: str, usdc: str, address: str) -> int:
    """Return ERC-20 balance in base units via eth_call balanceOf."""
    data = _BALANCE_OF_SELECTOR + address.lower().removeprefix("0x").rjust(64, "0")
    raw = _call(rpc_url, "eth_call", [{"to": usdc, "data": data}, "latest"])
    if not isinstance(raw, str) or not raw.startswith("0x"):
        raise RuntimeError(f"balanceOf returned no data for {address}")
    return int(raw, 16)


def receipt_status(rpc_url: str, tx_hash: str) -> bool:
    """True when the receipt exists and status == 0x1."""
    r = _call(rpc_url, "eth_getTransactionReceipt", [tx_hash])
    if not isinstance(r, dict):
        return False
    status = r.get("status")
    return status == "0x1" or status == 1
