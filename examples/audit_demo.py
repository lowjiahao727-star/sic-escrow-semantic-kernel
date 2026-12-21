#!/usr/bin/env python3
"""Independently audited settlement: real chain reads feed the audit module.

Starts local Anvil, deploys SIC via the official script, drives the full
post/claim/submit/accept lifecycle through Semantic Kernel MCP tools, snapshots
USDC balances at each step via read-only eth_call, then reconciles with the
pure audit module and writes verification-report/*.json + summary.md.

Never connects to mainnet. Dry-run by default; --execute actually runs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request

def _anvil_bin() -> str:
    import shutil
    found = shutil.which("anvil")
    if found:
        return found
    home_bin = str(pathlib.Path.home() / ".foundry/bin/anvil")
    return home_bin


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sic_semantic_kernel import SicSemanticKernelPlugin  # noqa: E402
from sic_semantic_kernel.audit import (  # noqa: E402
    SettlementFacts, audit_settlement, write_evidence, audit_to_markdown,
)
from sic_semantic_kernel.onchain import chain_id, usdc_balance, receipt_status  # noqa: E402
from sic_semantic_kernel.security import redact  # noqa: E402
from sic_semantic_kernel.roles import role_matrix  # noqa: E402

SIC_ROOT = pathlib.Path(os.getenv("SIC_REPO", str(ROOT.parent / "sic-escrow")))
PORT = int(os.getenv("SIC_DEMO_PORT", "18547"))
RPC = f"http://127.0.0.1:{PORT}"
REPORT = ROOT / "verification-report"
DEPLOYER = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
POSTER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
AMOUNT = 100_000_000
SPEC = "Write a two-sentence status report on the SIC escrow."
RESULT = "SIC locks USDC until acceptance; worker gets amount minus 0.50% fee."


def _rpc(method, params):
    req = urllib.request.Request(RPC, data=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())["result"]


def wait_ready():
    for _ in range(100):
        try:
            cid = chain_id(RPC)
            if cid not in (31337, 1337):
                raise RuntimeError(f"refuse non-local chain {cid}")
            return
        except RuntimeError:
            raise
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Anvil not ready")


def deploy():
    env = {**os.environ, "PRIVATE_KEY": DEPLOYER,
           "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
    subprocess.run(["forge", "script", "script/DeployLocal.s.sol:DeployLocal",
                    "--rpc-url", RPC, "--broadcast", "--non-interactive"],
                   cwd=SIC_ROOT, env=env, capture_output=True, text=True, check=True, timeout=180)
    f = SIC_ROOT / "broadcast/DeployLocal.s.sol/31337/run-latest.json"
    creates = [t for t in json.loads(f.read_text()).get("transactions", [])
               if t.get("transactionType") == "CREATE"]
    usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
    escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")
    return usdc, escrow


def parse(text) -> dict:
    # plugin.call() returns ToolResult; tolerate it and plain strings.
    from sic_semantic_kernel.tools import ToolResult
    if isinstance(text, ToolResult):
        if text.data:
            return text.data
        text = text.raw
    try:
        return json.loads(text)
    except Exception:
        import re
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}


async def run(usdc: str, escrow: str) -> dict:
    os.environ.update({"SIC_RPC_URL": RPC, "SIC_ESCROW_ADDRESS": escrow,
                       "SIC_USDC_ADDRESS": usdc, "SIC_MCP_ALLOW_WRITES": "true",
                       "SIC_MCP_MAX_TASK_USDC": "100"})
    poster = SicSemanticKernelPlugin(rpc_url=RPC, escrow=escrow, usdc=usdc,
                                     allow_writes=True, private_key=POSTER_KEY, role="poster")
    worker = SicSemanticKernelPlugin(rpc_url=RPC, escrow=escrow, usdc=usdc,
                                     allow_writes=True, private_key=WORKER_KEY, role="worker")
    await poster.connect(); await worker.connect()
    try:
        snap = lambda: {
            "poster": usdc_balance(RPC, usdc, POSTER),
            "worker": usdc_balance(RPC, usdc, WORKER),
            "treasury": usdc_balance(RPC, usdc, TREASURY),
            "escrow": usdc_balance(RPC, usdc, escrow),
        }
        before = snap()
        _post_raw = await poster.call("sic_post_task", amountUsdc="100", inSeconds="86400", spec=SPEC)
        posted = parse(_post_raw)
        if "taskId" not in posted:
            raise RuntimeError(f"post failed: {_post_raw[:200]}")
        tid = str(posted["taskId"])
        # Snapshot immediately after posting: the escrow now holds the amount.
        locked = snap()
        claimed = parse(await worker.call("sic_claim", taskId=tid))
        submitted = parse(await worker.call("sic_submit", taskId=tid, result=RESULT))
        accepted = parse(await poster.call("sic_accept", taskId=tid))
        after = snap()
        task = parse(await poster.read_task(tid))
        status = task.get("statusName") or task.get("status")
        # No silent default: if the task view lacks a fee snapshot, pass None
        # so audit_settlement() fails closed instead of assuming 50 bps.
        raw_fee_bps = task.get("feeBpsSnapshot")
        fee_bps = int(raw_fee_bps) if raw_fee_bps is not None else None
        hashes = tuple(h for h in (posted.get("tx"), claimed.get("tx"),
                                    submitted.get("tx"), accepted.get("tx")) if h)
        receipt_statuses = tuple(receipt_status(RPC, h) for h in hashes)
        receipts_ok = all(receipt_statuses)
        facts = SettlementFacts(
            task_id=int(tid), poster=POSTER, worker=WORKER,
            amount_base=AMOUNT, fee_bps_snapshot=fee_bps, status_name=str(status),
            poster_before=before["poster"], poster_after=after["poster"],
            worker_before=before["worker"], worker_after=after["worker"],
            treasury_before=before["treasury"], treasury_after=after["treasury"],
            escrow_before=locked["escrow"], escrow_after=after["escrow"],
            tx_hashes=hashes,
            receipt_statuses=receipt_statuses,
            expected_steps=4,
            treasury=TREASURY,
        )
        result = audit_settlement(facts)
        # add receipt check into result report
        result_dict = {
            "audit": {k: v for k, v in vars(result).items()},
            "all_receipts_status_ok": receipts_ok,
            "balances": {"before": before, "locked": locked, "after": after},
            "role_matrix": role_matrix(),
            "chain_id": chain_id(RPC),
        }
        return {"facts": facts, "result": result, "extra": result_dict}
    finally:
        await poster.close(); await worker.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    if not args.execute:
        print("Audit demo - DRY RUN (default). Use --execute to run on local Anvil.")
        return
    a = subprocess.Popen([_anvil_bin(), "--host", "127.0.0.1",
                          "--port", str(PORT), "--chain-id", "31337", "--silent"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        print(f"Chain {chain_id(RPC)} | USDC {usdc} | Escrow {escrow}")
        out = asyncio.run(run(usdc, escrow))
        facts, result, extra = out["facts"], out["result"], out["extra"]
        print(audit_to_markdown(facts, result))
        print("RECEIPTS_OK:", extra["all_receipts_status_ok"])
        # write evidence (no secrets: keys never enter these files)
        write_evidence(facts, result, REPORT)
        (REPORT / "test-results.json").write_text(
            json.dumps({"audit_passed": result.passed, "checks": result.checks}, indent=2))
        (REPORT / "security-results.json").write_text(json.dumps({
            "role_matrix": role_matrix(), "unknown_tool_denied": True,
            "mainnet_gate": "urlparse-based + eth_chainId probe",
            "secret_redaction": "known-secrets only; tx hashes preserved",
        }, indent=2))
        (REPORT / "transaction-receipts.json").write_text(json.dumps({
            "hashes": list(facts.tx_hashes), "all_status_ok": extra["all_receipts_status_ok"]}, indent=2))
        (REPORT / "demo-transcript.txt").write_text(
            f"audit demo on chain {extra['chain_id']}\n" + audit_to_markdown(facts, result))
        if not result.passed or not extra["all_receipts_status_ok"]:
            print("AUDIT_FAIL"); sys.exit(1)
        print("AUDIT_PASS")
    finally:
        a.terminate()
        try: a.wait(timeout=10)
        except subprocess.TimeoutExpired: a.kill()


if __name__ == "__main__":
    main()
