"""Read-only chain helpers for settlement evidence (no signing, no mainnet).

Uses raw JSON-RPC eth_call to read ERC-20 balances and receipt status. Pure
reads; never constructs or sends a transaction.
"""

from __future__ import annotations

import json
import urllib.request

MAX_RPC_RESPONSE_BYTES = 1_048_576  # 1 MiB hard cap

_BALANCE_OF_SELECTOR = "0x70a08231"  # balanceOf(address)


def _call(rpc_url: str, method: str, params: list, timeout: float = 10.0):
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"},
    )
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise RuntimeError(f"RPC redirect {code} refused")
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read(MAX_RPC_RESPONSE_BYTES)).get("result")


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


def get_receipt(rpc_url: str, tx_hash: str) -> dict | None:
    """Full transaction receipt (logs/topics/to/status) or None.

    None = pending (eth_getTransactionReceipt returns null), RPC error or
    malformed response. Callers must treat None as unknown, never as failure.
    """
    try:
        r = _call(rpc_url, "eth_getTransactionReceipt", [tx_hash])
    except Exception:
        return None
    return r if isinstance(r, dict) else None


def receipt_status(rpc_url: str, tx_hash: str) -> bool | None:
    """Receipt tri-state: True=status 0x1, False=status 0x0 (reverted),
    None=no receipt yet OR query failed (timeout/error/malformed).

    IMPORTANT: a missing receipt does NOT mean the transaction failed. It may
    be pending. Callers MUST map None to NEEDS_RECONCILIATION, never FAILED.
    """
    r = get_receipt(rpc_url, tx_hash)
    if r is None:
        return None  # pending or RPC failure
    status = r.get("status")
    if status == "0x1" or status == 1:
        return True
    if status == "0x0" or status == 0:
        return False
    return None  # malformed/unknown status -> needs reconciliation
