#!/usr/bin/env python3
"""SK edge-path demo (local Anvil, mock USDC, public dev keys).

Covers the settlement edge cases, all writes through kernel.invoke (the
protected SK MCP write tools):

  E1 dispute -> preview_resolve -> resolve 0%    -> Refunded
  E2 dispute -> preview_resolve -> resolve 50%   -> Resolved
  E3 dispute -> preview_resolve -> resolve 100%  -> Accepted
  E4 cancel an open task                         -> Cancelled
  E5 refund after the deadline                   -> Refunded
  E6 finalize after the review window            -> Accepted
  E7 negative: poster self-claim is rejected     (stays Open)
  E8 negative: accept before submit is rejected  (stays Assigned)
  E9 negative: cancel an Assigned task rejected  (stays Assigned)
  E10 negative: refund before deadline rejected  (stays Open)
  E11 negative: finalize before review window    (stays Submitted)

Every case asserts the exact USDC balance deltas (poster/worker/treasury/
escrow) and the resulting task status. No mainnet, no real keys.
Output: verification-report/ultimate/sk-edge-execution.json
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from contextlib import asynccontextmanager

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from semantic_kernel.functions import KernelArguments

from sic_semantic_kernel.client import SicMcpClient
from sic_semantic_kernel.kernel_guard import ProtectedKernelTools
from sic_semantic_kernel.onchain import chain_id, receipt_status, usdc_balance
from sic_semantic_kernel.version import MCP_NPX_ARGS

SIC_ROOT = pathlib.Path(os.getenv("SIC_REPO", str(ROOT.parent / "sic-escrow")))
PORT = int(os.getenv("SK_EDGE_PORT", "18569"))
RPC = f"http://127.0.0.1:{PORT}"
DEPLOYER = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
ARBITER_KEY = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"
POSTER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
ARBITER = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"
REVIEW_WINDOW = 3 * 24 * 3600
AMOUNT = 1_000_000  # 1 USDC in base units
FEE = 5_000        # 0.005 USDC (50 bps)


def _bin(name):
    return shutil.which(name) or str(pathlib.Path.home() / ".foundry/bin" / name)


def wait_ready():
    for _ in range(100):
        try:
            if chain_id(RPC) != 31337:
                raise RuntimeError("non-local chain")
            return
        except RuntimeError:
            raise
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Anvil not ready")


def deploy():
    env = {**os.environ, "PRIVATE_KEY": DEPLOYER,
           "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
    subprocess.run(["forge", "script", "script/DeployLocal.s.sol:DeployLocal", "--rpc-url", RPC,
                    "--broadcast", "--non-interactive"], cwd=SIC_ROOT, env=env,
                   capture_output=True, text=True, check=True, timeout=180)
    d = json.loads((SIC_ROOT / "broadcast/DeployLocal.s.sol/31337/run-latest.json").read_text())
    cs = [t for t in d.get("transactions", []) if t.get("transactionType") == "CREATE"]
    return (next(t["contractAddress"] for t in cs if t["contractName"] == "MockUSDC"),
            next(t["contractAddress"] for t in cs if t["contractName"] == "SICEscrow"))


def chain_now() -> int:
    """Latest block timestamp (the chain may be time-warped ahead of wall clock)."""
    req = urllib.request.Request(
        RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getBlockByNumber",
                              "params": ["latest", False]}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return int(json.loads(r.read())["result"]["timestamp"], 16)


def deadline_in(seconds: int) -> str:
    return str(chain_now() + seconds)


def warp(seconds: int) -> None:
    env = {**os.environ, "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
    subprocess.run([_bin("cast"), "rpc", "evm_increaseTime", str(seconds), "--rpc-url", RPC],
                   capture_output=True, check=False, env=env)
    subprocess.run([_bin("cast"), "rpc", "evm_mine", "--rpc-url", RPC],
                   capture_output=True, check=False, env=env)


@asynccontextmanager
async def agent_kernel(key: str, role: str, escrow: str, usdc: str):
    """One independent SK Kernel with protected SIC functions registered."""
    env = {"SIC_RPC_URL": RPC, "SIC_ESCROW_ADDRESS": escrow, "SIC_USDC_ADDRESS": usdc,
           "SIC_MCP_ALLOW_WRITES": "true", "SIC_MCP_MAX_TASK_USDC": "10", "SIC_PRIVATE_KEY": key}
    params = StdioServerParameters(command="npx", args=list(MCP_NPX_ARGS), env=env)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        client = SicMcpClient(rpc_url=RPC, escrow=escrow, usdc=usdc,
                              role=role, allow_writes=True, private_key=key)
        from semantic_kernel.connectors.mcp import MCPStdioPlugin
        plugin = MCPStdioPlugin(name="SIC", command="npx", args=list(MCP_NPX_ARGS), env=env)
        plugin.session = session
        client._mcp = plugin
        client._validate_network()
        from sic_semantic_kernel.client import FrozenSecurityConfig
        client._frozen = FrozenSecurityConfig(role=role, allow_writes=True, has_key=True,
                                              chain_id=31337, network="local-anvil")
        client._chain_prober = lambda _u: 31337
        from sic_semantic_kernel.tools import SicTools
        guard = ProtectedKernelTools(client, SicTools(client))
        kernel = guard.register()
        yield kernel, guard, client


async def invoke(kernel, guard, tool, **kwargs):
    fn = kernel.plugins["SIC"][tool]
    before = len(guard.audit_events())
    try:
        result = await kernel.invoke(fn, arguments=KernelArguments(**kwargs))
    except Exception as exc:  # guard/role rejection or MCP error -> negative case
        events = guard.audit_events()[before:]
        return {"tool": tool, "data": {}, "text": "",
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                "audit": len(events)}
    events = guard.audit_events()[before:]
    text = str(result) if result is not None else ""
    data: dict = {}
    try:
        data = json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                data = json.loads(m.group(0))
            except Exception:
                data = {}
    err = None
    if isinstance(data, dict) and data.get("error"):
        err = str(data["error"])
    elif isinstance(data, dict) and data.get("isError") is True:
        err = text[:200]
    elif not data:
        err = text[:200] or "empty result"
    return {"tool": tool, "data": data, "text": text, "error": err, "audit": len(events)}


async def main_async(escrow, usdc):
    steps: list[dict] = []
    cases: list[dict] = []

    def balances():
        return {"poster": usdc_balance(RPC, usdc, POSTER),
                "worker": usdc_balance(RPC, usdc, WORKER),
                "treasury": usdc_balance(RPC, usdc, TREASURY),
                "escrow": usdc_balance(RPC, usdc, escrow)}

    async with agent_kernel(POSTER_KEY, "poster", escrow, usdc) as (pk, pg, _pc), \
               agent_kernel(WORKER_KEY, "worker", escrow, usdc) as (wk, wg, _wc), \
               agent_kernel(ARBITER_KEY, "arbiter", escrow, usdc) as (ak, ag, _ac):

        async def do(kernel, guard, tool, **kw):
            r = await invoke(kernel, guard, tool, **kw)
            steps.append({"tool": tool, "tx": r["data"].get("tx"),
                          "kernel_invoked": True, "audit": r["audit"],
                          "error": r["error"]})
            return r

        async def status(tid):
            r = await do(pk, pg, "sic_read_task", taskId=str(tid))
            return r["data"].get("statusName")

        def record(name, before, after, expected_delta, got_status, want_status,
                   rejected_tool=None, rejected_ok=True):
            delta = {k: after[k] - before[k] for k in before}
            ok = (delta == expected_delta and got_status == want_status and rejected_ok)
            cases.append({"case": name, "delta": delta, "expected_delta": expected_delta,
                          "status": got_status, "expected_status": want_status,
                          "rejected_tool": rejected_tool, "rejected_ok": rejected_ok,
                          "ok": ok})

        # E1: dispute -> preview -> resolve 0% -> Refunded (full refund, no fee)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(3600),
                     spec="edge resolve 0%", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        await do(wk, wg, "sic_submit", taskId=tid, result="work")
        await do(pk, pg, "sic_dispute", taskId=tid, reason="quality")
        await do(ak, ag, "sic_preview_resolve", taskId=tid, workerBps="0")
        await do(ak, ag, "sic_resolve", taskId=tid, workerShareBps=0)
        record("E1 resolve 0%", b, balances(),
               {"poster": 0, "worker": 0, "treasury": 0, "escrow": 0},
               await status(tid), "Refunded")

        # E2: dispute -> preview -> resolve 50% -> Resolved (0.4975 worker, 0.5 poster, 0.0025 fee)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(3600),
                     spec="edge resolve 50%", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        await do(wk, wg, "sic_submit", taskId=tid, result="work")
        await do(pk, pg, "sic_dispute", taskId=tid, reason="quality")
        await do(ak, ag, "sic_preview_resolve", taskId=tid, workerBps="5000")
        await do(ak, ag, "sic_resolve", taskId=tid, workerShareBps=5000)
        record("E2 resolve 50%", b, balances(),
               {"poster": -AMOUNT // 2, "worker": 497_500, "treasury": 2_500, "escrow": 0},
               await status(tid), "Resolved")

        # E3: dispute -> preview -> resolve 100% -> Accepted (0.995 worker, 0.005 fee)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(3600),
                     spec="edge resolve 100%", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        await do(wk, wg, "sic_submit", taskId=tid, result="work")
        await do(pk, pg, "sic_dispute", taskId=tid, reason="quality")
        await do(ak, ag, "sic_preview_resolve", taskId=tid, workerBps="10000")
        await do(ak, ag, "sic_resolve", taskId=tid, workerShareBps=10000)
        record("E3 resolve 100%", b, balances(),
               {"poster": -AMOUNT, "worker": 995_000, "treasury": FEE, "escrow": 0},
               await status(tid), "Accepted")

        # E4: cancel an open task -> Cancelled, full refund
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(3600),
                     spec="edge cancel")
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        await do(pk, pg, "sic_cancel", taskId=tid)
        record("E4 cancel", b, balances(),
               {"poster": 0, "worker": 0, "treasury": 0, "escrow": 0},
               await status(tid), "Cancelled")

        # E5: refund after the deadline -> Refunded, full refund
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(60),
                     spec="edge refund")
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        warp(3600)
        await do(pk, pg, "sic_refund", taskId=tid)
        record("E5 refund after deadline", b, balances(),
               {"poster": 0, "worker": 0, "treasury": 0, "escrow": 0},
               await status(tid), "Refunded")

        # E6: finalize after the review window -> Accepted (0.995 worker, 0.005 fee)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(86400),
                     spec="edge finalize", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        await do(wk, wg, "sic_submit", taskId=tid, result="work")
        warp(REVIEW_WINDOW + 60)
        await do(pk, pg, "sic_finalize", taskId=tid)
        record("E6 finalize", b, balances(),
               {"poster": -AMOUNT, "worker": 995_000, "treasury": FEE, "escrow": 0},
               await status(tid), "Accepted")

        # E7: negative - poster cannot claim their own task (stays Open)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(3600),
                     spec="edge self-claim")
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        r = await do(pk, pg, "sic_claim", taskId=tid)
        record("E7 self-claim rejected", b, balances(),
               {"poster": -AMOUNT, "worker": 0, "treasury": 0, "escrow": AMOUNT},
               await status(tid), "Open", rejected_tool="sic_claim",
               rejected_ok=r["error"] is not None)
        await do(pk, pg, "sic_cancel", taskId=tid)  # clean up

        # E8: negative - accept before submit is rejected (stays Assigned)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(60),
                     spec="edge early accept", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        r = await do(pk, pg, "sic_accept", taskId=tid)
        record("E8 early accept rejected", b, balances(),
               {"poster": -AMOUNT, "worker": 0, "treasury": 0, "escrow": AMOUNT},
               await status(tid), "Assigned", rejected_tool="sic_accept",
               rejected_ok=r["error"] is not None)
        warp(3600)
        await do(pk, pg, "sic_refund", taskId=tid)  # clean up

        # E9: negative - cancel is only allowed on Open (Assigned must fail)
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(60),
                     spec="edge cancel assigned", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        r = await do(pk, pg, "sic_cancel", taskId=tid)
        record("E9 cancel Assigned rejected", b, balances(),
               {"poster": -AMOUNT, "worker": 0, "treasury": 0, "escrow": AMOUNT},
               await status(tid), "Assigned", rejected_tool="sic_cancel",
               rejected_ok=r["error"] is not None)
        warp(3600)
        await do(pk, pg, "sic_refund", taskId=tid)  # clean up

        # E10: negative - refund is only allowed after the deadline
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(3600),
                     spec="edge refund early")
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        r = await do(pk, pg, "sic_refund", taskId=tid)
        record("E10 refund early rejected", b, balances(),
               {"poster": -AMOUNT, "worker": 0, "treasury": 0, "escrow": AMOUNT},
               await status(tid), "Open", rejected_tool="sic_refund",
               rejected_ok=r["error"] is not None)
        await do(pk, pg, "sic_cancel", taskId=tid)  # clean up

        # E11: negative - finalize is only allowed after the review window
        b = balances()
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", deadline=deadline_in(86400),
                     spec="edge finalize early", worker=WORKER)
        if "taskId" not in p["data"]:
            raise RuntimeError("post_task failed: " + (p["text"] or "")[:300])
        tid = str(p["data"]["taskId"])
        await do(wk, wg, "sic_submit", taskId=tid, result="work")
        r = await do(pk, pg, "sic_finalize", taskId=tid)
        record("E11 finalize early rejected", b, balances(),
               {"poster": -AMOUNT, "worker": 0, "treasury": 0, "escrow": AMOUNT},
               await status(tid), "Submitted", rejected_tool="sic_finalize",
               rejected_ok=r["error"] is not None)
        await do(pk, pg, "sic_accept", taskId=tid)  # clean up (Submitted)

    bal = balances()
    checks = {
        "kernel_invocations": all(s["kernel_invoked"] for s in steps),
        "audit_events": all(s["audit"] > 0 for s in steps),
        "all_receipts": all(receipt_status(RPC, s["tx"]) is True
                            for s in steps if s.get("tx")),
        "balances_integer": all(isinstance(v, int) and v >= 0 for v in bal.values()),
        "all_cases_ok": all(c["ok"] for c in cases),
        "escrow_drained": bal["escrow"] == 0,
    }
    return {"mode": "REAL Anvil + real SK Kernel.invoke (no fake MCP)",
            "cases": cases, "steps": steps, "balances": bal,
            "checks": checks, "passed": all(checks.values())}


def main() -> int:
    out = ROOT / "verification-report" / "ultimate" / "sk-edge-execution.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    a = subprocess.Popen([_bin("anvil"), "--host", "127.0.0.1", "--port", str(PORT),
                          "--chain-id", "31337", "--silent"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        env = {**os.environ, "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
        subprocess.run([_bin("cast"), "send", ARBITER, "--value", "1ether", "--rpc-url", RPC,
                        "--private-key", DEPLOYER], capture_output=True, check=True, env=env)
        rep = asyncio.run(main_async(escrow, usdc))
        out.write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
        for c in rep["cases"]:
            print(f"[SK-EDGE] {c['case']:28} status={c['status']:10} ok={c['ok']}")
        print("SK_EDGE:", "PASS" if rep["passed"] else "FAIL")
        return 0 if rep["passed"] else 1
    finally:
        a.terminate()
        try:
            a.wait(timeout=10)
        except subprocess.TimeoutExpired:
            a.kill()


if __name__ == "__main__":
    raise SystemExit(main())
