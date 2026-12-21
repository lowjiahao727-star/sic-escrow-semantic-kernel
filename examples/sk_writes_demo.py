#!/usr/bin/env python3
"""Two-agent flow driven ENTIRELY through Semantic Kernel + sic-escrow-mcp write tools.

Unlike two_agent_demo.py (which uses the SDK for settlement), this script makes
every state-changing call -- post, claim, submit, accept -- through the Semantic
Kernel plugin's MCP tools. Two SK plugin instances are used, one per agent signer,
because the MCP server uses a single SIC_PRIVATE_KEY per process.

Dry-run by default (signs nothing). --execute runs on local Anvil only.
Public Foundry development keys; refuses any chain id other than 31337/1337.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import re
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
SIC_ROOT = pathlib.Path(os.getenv("SIC_REPO", str(ROOT.parent / "sic-escrow")))
PORT = int(os.getenv("SIC_DEMO_PORT", "18546"))
RPC = f"http://127.0.0.1:{PORT}"
sys.path.insert(0, str(ROOT))
from sic_semantic_kernel import SicSemanticKernelPlugin  # noqa: E402

# Public Anvil development keys from the Foundry book (no value).
DEPLOYER = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
POSTER_ADDR = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER_ADDR = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
SPEC = "Write a two-sentence status report on the SIC escrow."
RESULT = "SIC locks USDC until acceptance; worker gets amount minus 0.50% fee."


def rpc_call(method: str, params: list) -> object:
    req = urllib.request.Request(
        RPC,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())["result"]


def wait_ready() -> None:
    for _ in range(100):
        try:
            cid = rpc_call("eth_chainId", [])
            if int(cid, 16) not in (31337, 1337):
                raise RuntimeError(f"refuse non-local chain {cid}")
            return
        except RuntimeError:
            raise
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Anvil did not become ready")


def deploy() -> tuple[str, str]:
    env = {**os.environ, "PRIVATE_KEY": DEPLOYER,
           "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
    subprocess.run(
        ["forge", "script", "script/DeployLocal.s.sol:DeployLocal", "--rpc-url", RPC, "--broadcast", "--non-interactive"],
        cwd=SIC_ROOT, env=env, capture_output=True, text=True, check=True, timeout=180,
    )
    f = SIC_ROOT / "broadcast/DeployLocal.s.sol/31337/run-latest.json"
    data = json.loads(f.read_text())
    creates = [t for t in data.get("transactions", []) if t.get("transactionType") == "CREATE"]
    usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
    escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")
    return usdc, escrow


def parse_json_tool(text) -> dict:
    """SIC write tools return pretty JSON; accept ToolResult or plain str."""
    from sic_semantic_kernel.tools import ToolResult
    if isinstance(text, ToolResult):
        if text.data:
            return text.data
        text = text.raw
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise RuntimeError(f"tool did not return JSON (empty={not text}, len={len(text)}): {text[:300]!r}")


async def main_async(usdc: str, escrow: str) -> list[str]:
    lines: list[str] = []

    def make(key: str, role: str) -> SicSemanticKernelPlugin:
        os.environ.update({
            "SIC_RPC_URL": RPC, "SIC_ESCROW_ADDRESS": escrow, "SIC_USDC_ADDRESS": usdc,
            "SIC_MCP_ALLOW_WRITES": "true",
        })
        return SicSemanticKernelPlugin(rpc_url=RPC, escrow=escrow, usdc=usdc,
                                       allow_writes=True, private_key=key, role=role)

    poster = make(POSTER_KEY, "poster")
    worker = make(WORKER_KEY, "worker")
    await poster.connect()
    await worker.connect()
    try:
        # All four state-changing calls go through the SK plugin's MCP tools.
        p = parse_json_tool(await poster.call("sic_post_task", amountUsdc="5", inSeconds="86400", spec=SPEC))
        tx_post = p.get("tx")
        task_id = p.get("taskId")
        lines.append(f"1. SK poster sic_post_task -> task {task_id}, tx {tx_post}")
        assert tx_post and task_id, p

        c = parse_json_tool(await worker.call("sic_claim", taskId=str(task_id)))
        lines.append(f"2. SK worker sic_claim -> tx {c.get('tx')}, status {c.get('status')}")
        assert c.get("tx"), c

        s = parse_json_tool(await worker.call("sic_submit", taskId=str(task_id), result=RESULT))
        lines.append(f"3. SK worker sic_submit -> tx {s.get('tx')}, status {s.get('status')}")
        assert s.get("tx"), s

        a = parse_json_tool(await poster.call("sic_accept", taskId=str(task_id)))
        lines.append(f"4. SK poster sic_accept -> tx {a.get('tx')}, status {a.get('status')}")
        assert a.get("tx") and a.get("status") == "Accepted", a

        rt = parse_json_tool(await poster.call("sic_read_task", taskId=str(task_id)))
        lines.append(f"5. SK sic_read_task -> status {rt.get('statusName') or rt.get('status')}, amount {rt.get('amount')}")
        lines.append("SK_WRITES_PASS: post/claim/submit/accept all issued through Semantic Kernel MCP tools")
    finally:
        await poster.close()
        await worker.close()
    return lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    if not args.execute:
        print("SK write-tools demo - DRY RUN (default, signs nothing)")
        print("Run with --execute to drive post/claim/submit/accept entirely through Semantic Kernel.")
        return
    print("SK write-tools demo - EXECUTE (all writes via Semantic Kernel MCP tools)")
    anvil_bin = _anvil_bin()
    anvil = subprocess.Popen([anvil_bin, "--host", "127.0.0.1", "--port", str(PORT), "--chain-id", "31337", "--silent"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        print(f"Chain 31337 (anvil) | USDC {usdc} | Escrow {escrow}")
        for line in asyncio.run(main_async(usdc, escrow)):
            print("  " + line)
        print("\nSK write-tools demo passed.")
    finally:
        anvil.terminate()
        try:
            anvil.wait(timeout=10)
        except subprocess.TimeoutExpired:
            anvil.kill()


if __name__ == "__main__":
    main()
