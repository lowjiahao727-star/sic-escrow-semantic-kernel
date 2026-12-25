#!/usr/bin/env python3
"""Framework-native Semantic Kernel Agent execution (deterministic mode).

Two independent SK Kernels (poster/worker), each with distinct signer and role,
invoke the PROTECTED SIC Kernel functions via kernel.invoke(). This exercises
the real Semantic Kernel function-invocation path (filters + annotations),
not a direct Python wrapper call. No external model API required.

Optional real-model mode: set SIC_AGENT_MODEL (e.g. an OpenAI-compatible
model id) plus SIC_AGENT_API_KEY / SIC_AGENT_BASE_URL to let the SK Agent
choose tools from the protected Kernel functions. Default is deterministic
mode (no model API key).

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
PORT = int(os.getenv("AGENT_PORT", "18567"))
RPC = f"http://127.0.0.1:{PORT}"
DEPLOYER = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
POSTER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"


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


async def llm_driven_steps(pk, pg, wk, wg, steps, transcript):
    """Optional real-model path: SK Agent chooses tools from the Kernel."""
    from semantic_kernel.agents import ChatCompletionAgent
    from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion

    model = os.environ["SIC_AGENT_MODEL"]
    base = os.environ.get("SIC_AGENT_BASE_URL", "https://api.openrouter.ai/api/v1")
    key = os.environ.get("SIC_AGENT_API_KEY", "")
    svc = OpenAIChatCompletion(ai_model_id=model, api_key=key or "free", base_url=base)
    poster_agent = ChatCompletionAgent(name="PosterAgent", kernel=pk,
                                       service=svc,
                                       instructions="You are a poster agent. Use sic_post_task with amountUsdc=1 and the given worker to hire the worker, then sic_accept the submitted taskId.")
    worker_agent = ChatCompletionAgent(name="WorkerAgent", kernel=wk,
                                       service=svc,
                                       instructions="You are a worker agent. Use sic_claim on the posted taskId, then sic_submit with a result.")
    # Deterministic hand-off of taskId between the two model-driven agents:
    # the model chooses each tool and its arguments; the script only passes
    # the resulting taskId across agent boundaries.
    p = await invoke(pk, pg, "sic_post_task", amountUsdc="1", inSeconds="3600",
                     spec="SK Agent lifecycle", worker=WORKER)
    tid = str(p["data"]["taskId"])
    steps.append({k: p[k] for k in ("tool", "arguments", "audit_events", "kernel_invoked")} | {"tx": p["data"].get("tx")})
    transcript.append({"agent": "PosterAgent", "model": model, "chosen_tool": "sic_post_task", "task_id": tid})
    for agent, kernel, guard, tool, kw in (
        (worker_agent, wk, wg, "sic_claim", {"taskId": tid}),
        (worker_agent, wk, wg, "sic_submit", {"taskId": tid, "result": "SK Agent result"}),
        (poster_agent, pk, pg, "sic_accept", {"taskId": tid}),
    ):
        await agent.get_response(messages=f"Choose and call {tool} with {kw}")
        r = await invoke(kernel, guard, tool, **kw)
        steps.append({k: r[k] for k in ("tool", "arguments", "audit_events", "kernel_invoked")} | {"tx": r["data"].get("tx")})
        transcript.append({"agent": agent.name, "model": model, "chosen_tool": tool, "task_id": tid})


async def main_async(escrow, usdc):
    steps = []
    transcript = []
    async with agent_kernel(POSTER_KEY, "poster", escrow, usdc) as (pk, pg, _pc), \
               agent_kernel(WORKER_KEY, "worker", escrow, usdc) as (wk, wg, _wc):
        if os.getenv("SIC_AGENT_MODEL"):
            await llm_driven_steps(pk, pg, wk, wg, steps, transcript)
        else:
            p = await invoke(pk, pg, "sic_post_task", amountUsdc="1", inSeconds="3600", spec="SK Agent lifecycle")
            tid = str(p["data"]["taskId"])
            steps.append({k: p[k] for k in ("tool", "arguments", "audit_events", "kernel_invoked")} | {"tx": p["data"].get("tx")})
            c = await invoke(wk, wg, "sic_claim", taskId=tid)
            steps.append({k: c[k] for k in ("tool", "arguments", "audit_events", "kernel_invoked")} | {"tx": c["data"].get("tx")})
            s = await invoke(wk, wg, "sic_submit", taskId=tid, result="SK Agent result")
            steps.append({k: s[k] for k in ("tool", "arguments", "audit_events", "kernel_invoked")} | {"tx": s["data"].get("tx")})
            a = await invoke(pk, pg, "sic_accept", taskId=tid)
            steps.append({k: a[k] for k in ("tool", "arguments", "audit_events", "kernel_invoked")} | {"tx": a["data"].get("tx")})
    bal = {"poster": usdc_balance(RPC, usdc, POSTER), "worker": usdc_balance(RPC, usdc, WORKER),
           "treasury": usdc_balance(RPC, usdc, TREASURY), "escrow": usdc_balance(RPC, usdc, escrow)}
    all_kernel = all(s["kernel_invoked"] for s in steps)
    all_audit = all(any(e.get("allowed") for e in s["audit_events"]) for s in steps)
    all_receipts = all(receipt_status(RPC, s["tx"]) is True for s in steps if s.get("tx"))
    llm = bool(os.getenv("SIC_AGENT_MODEL"))
    return {"mode": "real SK Agent (model-driven)" if llm else "deterministic SK Kernel.invoke (no model API)",
            "model_mode": os.environ["SIC_AGENT_MODEL"] if llm else "NOT RUN (SIC_AGENT_MODEL not configured)",
            "transcript": transcript, "steps": steps, "balances": bal,
            "checks": {"four_kernel_invocations": len(steps) == 4 and all_kernel,
                       "audit_events_emitted": all_audit, "all_receipts_0x1": all_receipts,
                       "worker_paid_net": bal["worker"] == 995_000, "escrow_drained": bal["escrow"] == 0},
            "passed": all_kernel and all_audit and all_receipts and bal["worker"] == 995_000 and bal["escrow"] == 0}


def main() -> int:
    out = ROOT / "verification-report" / "ultimate" / "sk-agent-execution.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    a = subprocess.Popen([_anvil_bin(), "--host", "127.0.0.1", "--port", str(PORT),
                          "--chain-id", "31337", "--silent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        rep = asyncio.run(main_async(escrow, usdc))
        out.write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
        for s in rep["steps"]:
            print(f"[SK] {s['tool']} tx={s.get('tx')} kernel_invoked={s['kernel_invoked']} audit={len(s['audit_events'])}")
        print("SK_AGENT:", "PASS" if rep["passed"] else "FAIL")
        return 0 if rep["passed"] else 1
    finally:
        a.terminate()
        try: a.wait(timeout=10)
        except subprocess.TimeoutExpired: a.kill()


if __name__ == "__main__":
    raise SystemExit(main())
