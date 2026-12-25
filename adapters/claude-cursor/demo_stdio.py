#!/usr/bin/env python3
"""Claude Desktop / Cursor adapter demo: TWO real MCP stdio servers.

Reads adapters/claude-cursor/.mcp.json, starts local Anvil (mock USDC),
spawns `sic-poster` and `sic-worker` over MCP stdio (independent processes,
independent signer keys), verifies:
  1. both servers list all 15 SIC tools;
  2. read-only default from .mcp.json refuses write broadcast (dry-run);
  3. with writes explicitly enabled, poster posts, worker claims & submits,
     poster accepts -> exact 1 USDC balance split and status Accepted.

Local Anvil only. No model API key. No mainnet.
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from sic_semantic_kernel.onchain import chain_id, receipt_status, usdc_balance

HERE = pathlib.Path(__file__).resolve().parent
SIC_ROOT = pathlib.Path(os.environ.get("SIC_REPO", str(ROOT.parent / "sic-escrow")))
PORT = int(os.environ.get("CC_DEMO_PORT", "18620"))
RPC = f"http://127.0.0.1:{PORT}"

DEPLOYER = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
POSTER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"


def _bin(name: str) -> str:
    return shutil.which(name) or str(pathlib.Path.home() / ".foundry/bin" / name)


def wait_ready() -> None:
    for _ in range(120):
        try:
            cid = chain_id(RPC)
            if cid == 31337:
                return
            raise RuntimeError(f"non-local chain {cid}")
        except RuntimeError:
            raise
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Anvil not ready")


def deploy() -> tuple[str, str]:
    env = {**os.environ, "PRIVATE_KEY": DEPLOYER,
           "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.environ.get('PATH', '')}"}
    subprocess.run(
        ["forge", "script", "script/DeployLocal.s.sol:DeployLocal", "--rpc-url", RPC,
         "--broadcast", "--non-interactive"],
        cwd=SIC_ROOT, env=env, capture_output=True, text=True, check=True, timeout=180)
    d = json.loads((SIC_ROOT / "broadcast/DeployLocal.s.sol/31337/run-latest.json").read_text())
    cs = [t for t in d.get("transactions", []) if t.get("transactionType") == "CREATE"]
    return (next(t["contractAddress"] for t in cs if t["contractName"] == "MockUSDC"),
            next(t["contractAddress"] for t in cs if t["contractName"] == "SICEscrow"))


def server_params(cfg: dict, server_name: str, allow_writes: bool, key: str, usdc: str, escrow: str) -> StdioServerParameters:
    sc = cfg["mcpServers"][server_name]
    env = dict(sc.get("env") or {})
    # 用 .mcp.json 的字段结构，但指向本地 Anvil；主网开关保持关闭（本地链不需要 SIC_MAINNET）
    env.pop("SIC_MAINNET", None)
    env["SIC_RPC_URL"] = RPC
    env["SIC_ESCROW_ADDRESS"] = escrow
    env["SIC_USDC_ADDRESS"] = usdc
    env["SIC_PRIVATE_KEY"] = key
    env["SIC_MCP_ALLOW_WRITES"] = "true" if allow_writes else "false"
    # 清掉占位值字符串（若有），保证干净环境
    return StdioServerParameters(command=sc["command"], args=list(sc["args"]), env=env)


async def main_async(cfg: dict, usdc: str, escrow: str) -> dict:
    checks: dict[str, bool] = {}
    transcript: list[dict] = []

    # 1) 按 .mcp.json 原样（SIC_MCP_ALLOW_WRITES=false）启动 poster，验证只读门禁
    ro_params = server_params(cfg, "sic-poster", False, POSTER_KEY, usdc, escrow)
    async with stdio_client(ro_params) as (r, w), ClientSession(r, w) as ro_sess:
        await ro_sess.initialize()
        tools = [t.name for t in (await ro_sess.list_tools()).tools]
        checks["poster_tools_15"] = len(tools) == 15
        ro_res = await ro_sess.call_tool("sic_post_task", {"amountUsdc": "1", "inSeconds": "3600", "spec": "readonly check"})
        ro_txt = ro_res.content[0].text if ro_res.content and hasattr(ro_res.content[0], "text") else str(ro_res)
        ro_data = json.loads(ro_txt)
        checks["readonly_dry_run_no_tx"] = not ro_data.get("tx") and ro_data.get("dryRun") is not False
        transcript.append({"mode": "SIC_MCP_ALLOW_WRITES=false (from .mcp.json)", "tool": "sic_post_task",
                           "result": ro_data})

    # 2) 显式开启 writes 后，起独立 poster / worker 两个 stdio MCP 进程跑真实生命周期
    p_params = server_params(cfg, "sic-poster", True, POSTER_KEY, usdc, escrow)
    w_params = server_params(cfg, "sic-worker", True, WORKER_KEY, usdc, escrow)
    b0 = {k: usdc_balance(RPC, usdc, a) for k, a in
          (("poster", POSTER), ("worker", WORKER), ("treasury", TREASURY), ("escrow", escrow))}
    txs = []
    async with stdio_client(p_params) as (pr, pw), ClientSession(pr, pw) as ps, \
               stdio_client(w_params) as (wr, ww), ClientSession(wr, ww) as ws:
        await ps.initialize()
        await ws.initialize()
        wt = [t.name for t in (await ws.list_tools()).tools]
        checks["worker_tools_15"] = len(wt) == 15
        calls = [
            ("poster", ps, "sic_post_task", {"amountUsdc": "1", "inSeconds": "3600", "spec": "claude mcp dual-stdio"}),
            ("worker", ws, "sic_claim", None),  # fill taskId below
            ("worker", ws, "sic_submit", None),
            ("poster", ps, "sic_accept", None),
        ]
        tid = None
        for who, sess, tool, kw in calls:
            if tool == "sic_claim":
                kw = {"taskId": tid}
            elif tool == "sic_submit":
                kw = {"taskId": tid, "result": "Claude adapter result"}
            elif tool == "sic_accept":
                kw = {"taskId": tid}
            res = await sess.call_tool(tool, kw)
            txt0 = res.content[0].text if res.content and hasattr(res.content[0], "text") else str(res)
            try:
                data = json.loads(txt0)
            except Exception:
                raise RuntimeError(f"{who} {tool} non-JSON (isError={getattr(res,'isError',None)}): {txt0[:400]}")
            if tid is None:
                tid = str(data.get("taskId"))
            tx = data.get("tx")
            if tx:
                txs.append(tx)
            print(f"[CC-MCP] {who:6} {tool:14} tx={tx} status={data.get('status')}", flush=True)
            transcript.append({"client": who, "server": f"sic-{who}", "tool": tool, "arguments": kw, "response": data})
        task_res = await ps.call_tool("sic_read_task", {"taskId": tid})
        task = json.loads(task_res.content[0].text)
        checks["status_accepted"] = task.get("statusName") == "Accepted"

    b1 = {k: usdc_balance(RPC, usdc, a) for k, a in
          (("poster", POSTER), ("worker", WORKER), ("treasury", TREASURY), ("escrow", escrow))}
    delta = {k: b1[k] - b0[k] for k in b0}
    checks["balances_exact"] = delta == {"poster": -1_000_000, "worker": 995_000, "treasury": 5_000, "escrow": 0}
    checks["all_receipts_ok"] = bool(txs) and all(receipt_status(RPC, h) is True for h in txs)
    return {"mode": "Claude/Cursor .mcp.json -> two real MCP stdio servers (poster/worker)",
            "checks": checks, "delta_base": delta, "transcript": transcript,
            "passed": all(checks.values())}


def main() -> int:
    cfg = json.loads((HERE / ".mcp.json").read_text())
    anvil = subprocess.Popen([_bin("anvil"), "--host", "127.0.0.1", "--port", str(PORT),
                              "--chain-id", "31337", "--silent"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        rep = asyncio.run(main_async(cfg, usdc, escrow))
        out = ROOT / "verification-report" / "claude-cursor-stdio.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
        print("delta_base:", rep["delta_base"])
        print("CLAUDE_STDIO_DEMO:", "PASS" if rep["passed"] else "FAIL")
        return 0 if rep["passed"] else 1
    finally:
        anvil.terminate()
        try:
            anvil.wait(timeout=10)
        except subprocess.TimeoutExpired:
            anvil.kill()


if __name__ == "__main__":
    raise SystemExit(main())
