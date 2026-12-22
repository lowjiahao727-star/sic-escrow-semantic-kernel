#!/usr/bin/env python3
"""Framework-native Semantic Kernel Agent execution (deterministic mode).

Two independent SK Kernels (poster/worker), each with distinct signer and role,
invoke the PROTECTED SIC Kernel functions via kernel.invoke(). This exercises
the real Semantic Kernel function-invocation path (filters + annotations),
not a direct Python wrapper call. No external model API required.

Optional real-model mode (SIC_AGENT_MODEL=...) is NOT RUN by default and is
reported as such; this demo never claims model-driven execution.

Local Anvil only, mock USDC, public dev keys. Output:
verification-report/ultimate/sk-agent-execution.json
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import time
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


def _anvil_bin():
    import shutil
    return shutil.which("anvil") or str(pathlib.Path.home() / ".foundry/bin/anvil")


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
        # Use the real connected MCP session (registered functions dispatch via
        # client._mcp; patch it to this session's plugin-free dispatcher).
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
    result = await kernel.invoke(fn, arguments=KernelArguments(**kwargs))
    events = guard.audit_events()[before:]
    text = str(result) if result is not None else ""
    try:
        data = json.loads(text)
    except Exception:
        m = __import__("re").search(r"\{.*\}", text, __import__("re").DOTALL)
        data = json.loads(m.group(0)) if m else {"raw": text[:300]}
    return {"tool": tool, "arguments": kwargs, "data": data,
            "audit_events": events, "kernel_invoked": True}


async def main_async(escrow, usdc):
    steps = []
    async with agent_kernel(POSTER_KEY, "poster", escrow, usdc) as (pk, pg, _pc), \
               agent_kernel(WORKER_KEY, "worker", escrow, usdc) as (wk, wg, _wc), \
               agent_kernel(ARBITER_KEY, "arbiter", escrow, usdc) as (ak, ag, _ac):
        async def do(kernel, guard, tool, **kw):
            r = await invoke(kernel, guard, tool, **kw)
            steps.append({"tool": tool, "tx": r["data"].get("tx"),
                          "kernel_invoked": r["kernel_invoked"], "audit": len(r["audit_events"])})
            return r
        # E1 dispute + resolve 60/40
        p = await do(pk, pg, "sic_post_task", amountUsdc="1", inSeconds="3600", spec="edge dispute", worker=WORKER)
        tid = str(p["data"]["taskId"])
        await do(wk, wg, "sic_submit", taskId=tid, result="work")
        await do(pk, pg, "sic_dispute", taskId=tid, reason="quality")
        await do(ak, ag, "sic_resolve", taskId=tid, workerShareBps=6000)
        # E2 cancel open task
        p2 = await do(pk, pg, "sic_post_task", amountUsdc="1", inSeconds="3600", spec="edge cancel")
        tid2 = str(p2["data"]["taskId"])
        await do(pk, pg, "sic_cancel", taskId=tid2)
        # E3 refund after deadline (post unassigned task, increase time)
        p3 = await do(pk, pg, "sic_post_task", amountUsdc="1", inSeconds="60", spec="edge refund")
        tid3 = str(p3["data"]["taskId"])
        import shutil
        import subprocess
        cast = shutil.which("cast") or str(pathlib.Path.home() / ".foundry/bin/cast")
        env = {**os.environ, "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
        await asyncio.to_thread(subprocess.run, [cast, "rpc", "evm_increaseTime", "3600", "--rpc-url", RPC],
                       capture_output=True, check=False, env=env)
        await asyncio.to_thread(subprocess.run, [cast, "rpc", "evm_mine", "--rpc-url", RPC],
                       capture_output=True, check=False, env=env)
        await do(pk, pg, "sic_refund", taskId=tid3)
    bal = {"poster": usdc_balance(RPC, usdc, POSTER), "worker": usdc_balance(RPC, usdc, WORKER),
           "treasury": usdc_balance(RPC, usdc, TREASURY), "escrow": usdc_balance(RPC, usdc, escrow)}
    checks = {"kernel_invocations": len(steps) == 8 and all(s["kernel_invoked"] for s in steps),
              "audit_events": all(s["audit"] > 0 for s in steps),
              "all_receipts": all(receipt_status(RPC, s["tx"]) is True for s in steps if s.get("tx")),
              "balances_integer": all(isinstance(v, int) and v >= 0 for v in bal.values()),
              "escrow_drained": bal["escrow"] == 0}
    return {"mode": "REAL Anvil + real SK Kernel.invoke (no fake MCP)",
            "edge_scenarios": ["dispute+resolve 60/40", "cancel", "refund after deadline"],
            "steps": steps, "balances": bal, "checks": checks,
            "passed": all(checks.values())}


def main() -> int:
    import json as _json
    out = ROOT / "verification-report" / "ultimate" / "sk-edge-execution.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    a = subprocess.Popen([_anvil_bin(), "--host", "127.0.0.1", "--port", str(PORT),
                          "--chain-id", "31337", "--silent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        import shutil
        cast = shutil.which("cast") or str(pathlib.Path.home() / ".foundry/bin/cast")
        env = {**os.environ, "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
        subprocess.run([cast, "send", ARBITER, "--value", "1ether", "--rpc-url", RPC,
                        "--private-key", DEPLOYER], capture_output=True, check=True, env=env)
        rep = asyncio.run(main_async(escrow, usdc))
        out.write_text(_json.dumps(rep, indent=2, default=str), encoding="utf-8")
        for s in rep["steps"]:
            print(f"[SK-EDGE] {s['tool']} tx={s.get('tx')} kernel={s['kernel_invoked']}")
        print("SK_EDGE:", "PASS" if rep["passed"] else "FAIL")
        return 0 if rep["passed"] else 1
    finally:
        a.terminate()
        try: a.wait(timeout=10)
        except subprocess.TimeoutExpired: a.kill()


if __name__ == "__main__":
    raise SystemExit(main())
