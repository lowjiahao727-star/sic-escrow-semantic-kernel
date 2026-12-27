#!/usr/bin/env python3
"""Base Sepolia (84532) Post -> Claim -> Submit -> Accept round trip.

Testnet-only. Hard-refuses Base mainnet (8453) and any chain other than 84532.
Requires two dedicated low-balance testnet wallets funded with test ETH and
Circle test USDC (0x036CbD53842c5426634e7929541eC2318f3dCF7e).

Env:
  SIC_SEPOLIA_RPC        default https://base-sepolia-rpc.publicnode.com
  SIC_ESCROW_ADDRESS     deployed SICEscrow/SICEscrowV04 on Base Sepolia
  SIC_USDC_ADDRESS       default 0x036CbD53842c5426634e7929541eC2318f3dCF7e
  SIC_POSTER_KEY         testnet poster private key
  SIC_WORKER_KEY         testnet worker private key
  SIC_AMOUNT_USDC        default 1
  SIC_REPORT             default verification-report/base-sepolia-roundtrip.json
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sic_semantic_kernel import SicSemanticKernelPlugin

CHAIN_SEPOLIA = 84532
DEFAULT_RPC = "https://base-sepolia-rpc.publicnode.com"
DEFAULT_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
SPEC = "Base Sepolia testnet escrow round-trip verification (no real funds)."
RESULT = "Testnet task delivered; settlement verified on-chain."


def rpc_call(rpc: str, method: str, params: list) -> object:
    req = urllib.request.Request(
        rpc,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())["result"]


def parse_json_tool(text) -> dict:
    from sic_semantic_kernel.tools import ToolResult
    if isinstance(text, ToolResult):
        if text.data:
            return text.data
        text = text.raw
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise RuntimeError(f"tool did not return JSON: {text[:300]!r}")


async def main() -> None:
    rpc = os.getenv("SIC_SEPOLIA_RPC", DEFAULT_RPC)
    escrow = os.getenv("SIC_ESCROW_ADDRESS", "")
    usdc = os.getenv("SIC_USDC_ADDRESS", DEFAULT_USDC)
    poster_key = os.getenv("SIC_POSTER_KEY", "")
    worker_key = os.getenv("SIC_WORKER_KEY", "")
    amount = os.getenv("SIC_AMOUNT_USDC", "1")
    report = pathlib.Path(os.getenv("SIC_REPORT", str(ROOT / "verification-report/base-sepolia-roundtrip.json")))

    if not escrow or not poster_key or not worker_key:
        raise SystemExit("Set SIC_ESCROW_ADDRESS, SIC_POSTER_KEY, SIC_WORKER_KEY first.")

    chain_id = int(rpc_call(rpc, "eth_chainId", []), 16)
    if chain_id == 8453:
        raise SystemExit("REFUSED: Base mainnet (8453) is not allowed by this testnet script.")
    if chain_id != CHAIN_SEPOLIA:
        raise SystemExit(f"REFUSED: expected Base Sepolia (84532), got chainId {chain_id}")
    if usdc.lower() == "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913":
        raise SystemExit("REFUSED: Base mainnet USDC address on testnet script.")

    # Mainnet gate stays off; sepolia.base.org is recognized as a testnet host by
    # sic_guardrails.security.is_local_rpc. Other Sepolia RPC hosts need SIC_MAINNET
    # as the generic live-network opt-in, while chainId is pinned to 84532 here.
    os.environ.update({
        "SIC_RPC_URL": rpc,
        "SIC_ESCROW_ADDRESS": escrow,
        "SIC_USDC_ADDRESS": usdc,
        "SIC_MCP_ALLOW_WRITES": "true",
    })

    def make(key: str, role: str) -> SicSemanticKernelPlugin:
        return SicSemanticKernelPlugin(
            rpc_url=rpc, escrow=escrow, usdc=usdc,
            allow_writes=True, private_key=key, role=role,
        )

    poster, worker = make(poster_key, "poster"), make(worker_key, "worker")
    await poster.connect()
    await worker.connect()
    steps = []
    try:
        p = parse_json_tool(await poster.call("sic_post_task", amountUsdc=amount, inSeconds="86400", spec=SPEC))
        tx_post, task_id = p.get("tx"), p.get("taskId")
        assert tx_post and task_id, p
        steps.append({"step": "post", "tool": "sic_post_task", "taskId": task_id, "tx": tx_post})

        c = parse_json_tool(await worker.call("sic_claim", taskId=str(task_id)))
        assert c.get("tx"), c
        steps.append({"step": "claim", "tool": "sic_claim", "tx": c["tx"], "status": c.get("status")})

        s = parse_json_tool(await worker.call("sic_submit", taskId=str(task_id), result=RESULT))
        assert s.get("tx"), s
        steps.append({"step": "submit", "tool": "sic_submit", "tx": s["tx"], "status": s.get("status")})

        a = parse_json_tool(await poster.call("sic_accept", taskId=str(task_id)))
        assert a.get("tx"), a
        steps.append({"step": "accept", "tool": "sic_accept", "tx": a["tx"], "status": a.get("status")})

        t = parse_json_tool(await poster.call("sic_read_task", taskId=str(task_id)))
    finally:
        await poster.close()
        await worker.close()

    receipts = {}
    for st in steps:
        r = rpc_call(rpc, "eth_getTransactionReceipt", [st["tx"]])
        receipts[st["tx"]] = None if r is None else int(r["status"], 16)
        st["receipt_status"] = receipts[st["tx"]]

    out = {
        "network": "base-sepolia",
        "chain_id": chain_id,
        "rpc": rpc,
        "escrow": escrow,
        "usdc": usdc,
        "amount_usdc": amount,
        "final_task": t,
        "steps": steps,
        "all_receipts_ok": all(v == 1 for v in receipts.values()),
        "mainnet_executed": False,
    }
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(out, indent=2) + "\n")
    print(f"BASE_SEPOLIA_ROUNDTRIP: {'PASS' if out['all_receipts_ok'] else 'FAIL'} -> {report}")
    if not out["all_receipts_ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
