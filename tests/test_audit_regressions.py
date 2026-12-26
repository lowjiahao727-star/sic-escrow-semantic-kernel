"""Audit hardening regressions for the 0.2.0 guardrail fixes.

Six boundary bugs found by source review, each with an attack PoC:

  1. adapters leaked budget reservations (guard_tool_call reserved, nothing
     ever committed/released -> 1001 non-executed calls locked the budget);
  2. unknown outcomes had no lifecycle (run_guarded must mark_uncertain and
     never release; only explicit NOT_BROADCAST may release);
  3. mainnet_authorized=False was ignored (env SIC_MAINNET=1 bypassed it);
  4. verify_settlement accepted a forged topic containing the task id;
  5. verify_settlement ignored the event signature and amount;
  6. the MCP proxy spawned a new upstream session for every call.

Plus an end-to-end check that the guarded proxy with --allow-writes really
broadcasts on a local Anvil and the task ends Accepted.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

import sic_guardrails as g
from sic_guardrails.keccak import event_topic

ROOT = Path(__file__).resolve().parents[1]

TASK_ACCEPTED = "TaskAccepted(uint256,address,uint256,uint256)"
TASK_REFUNDED = "TaskRefunded(uint256,address,uint256)"
ESCROW = "0x" + "11" * 20
TX = "0x" + "ab" * 32


def _task_topic(task_id: int) -> str:
    return "0x" + format(task_id, "064x")


def _accept_receipt(task_id: int = 7, worker_net: int = 995_000, fee: int = 5_000) -> dict:
    data = "0x" + format(worker_net, "064x") + format(fee, "064x")
    return {
        "transactionHash": TX,
        "status": "0x1",
        "to": ESCROW,
        "logs": [{
            "address": ESCROW,
            "topics": [event_topic(TASK_ACCEPTED), _task_topic(task_id),
                       "0x" + "22" * 32],
            "data": data,
        }],
    }


def _adapter(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- 1. leak
def test_adapters_budget_leak_1001_calls(tmp_path):
    """1001 adapter calls that broadcast nothing must not lock the budget."""
    from sic_guardrails import BudgetLedger, GuardPolicy

    for label, path, builder in (
        ("langchain", "adapters/langchain/langchain_sic_tools.py", "build_langchain_tools"),
        ("crewai", "adapters/crewai/crewai_sic_tools.py", "build_crewai_tools"),
    ):
        led = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
        pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
        mod = _adapter(path, f"{label}_leak")
        tools = {t["name"]: t for t in getattr(mod, builder)(policy=pol)}
        for i in range(1001):
            r = tools["sic_post_task"]["func"](amountUsdc="1")
            assert r["ok"] is True, f"{label} call {i} failed: {r}"
        snap = led.snapshot()
        assert snap["reserved_base"] == 0
        assert snap["spent_base"] == 0
        assert snap["uncertain_exposure_base"] == 0

    # ElizaOS adapter, same 1001-call attack.
    led = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
    mod = _adapter("adapters/elizaos/plugin-sic-escrow-guardrails.py", "eliza_leak")
    acts = {a["name"]: a for a in mod.build_actions(policy=pol)}
    for i in range(1001):
        assert acts["sic_post_task"]["handler"]({"amountUsdc": "1"})["ok"] is True, i
    assert led.snapshot()["reserved_base"] == 0
    assert led.snapshot()["spent_base"] == 0


# ------------------------------------------------- 2. unknown -> uncertain
def test_run_guarded_unknown_marks_uncertain_never_released():
    led = g.BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    pol = g.GuardPolicy(allow_writes=True, has_key=True, budget=led)

    def timeout_forward():
        raise RuntimeError("rpc timeout: broadcast outcome unknown")

    with pytest.raises(RuntimeError):
        g.run_guarded("poster", "sic_post_task", {"amountUsdc": "1"},
                      timeout_forward, pol)
    snap = led.snapshot()
    assert snap["uncertain_exposure_base"] == 1_000_000
    assert snap["reserved_base"] == 0
    # Capacity is NOT freed: the next reservation must fail.
    with pytest.raises(g.BudgetError):
        g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1"}, policy=pol)
    # Reconciling to "not broadcast" still never frees capacity.
    rid = next(iter(snap["uncertain"]))
    led.resolve_uncertain(rid, commit=False)
    snap = led.snapshot()
    assert snap["consumed_uncertain_base"] == 1_000_000
    assert snap["uncertain_exposure_base"] == 0
    with pytest.raises(g.BudgetError):
        g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1"}, policy=pol)


def test_run_guarded_explicit_not_broadcast_releases():
    led = g.BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    pol = g.GuardPolicy(allow_writes=True, has_key=True, budget=led)

    class NotBroadcast(RuntimeError):
        error_code = "NOT_BROADCAST"

    def forward():
        raise NotBroadcast("signer refused before send")

    with pytest.raises(NotBroadcast):
        g.run_guarded("poster", "sic_post_task", {"amountUsdc": "1"}, forward, pol)
    snap = led.snapshot()
    assert snap["reserved_base"] == 0
    assert snap["uncertain_exposure_base"] == 0
    # Capacity is available again.
    assert g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1"},
                             policy=pol).reservation


def test_run_guarded_commits_only_on_verified_receipt():
    # Verified 0x1 receipt -> commit.
    led = g.BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    pol = g.GuardPolicy(allow_writes=True, has_key=True, budget=led)
    expected = {"escrow": ESCROW, "task_id": 7, "event": TASK_ACCEPTED,
                "amount_base": 1_000_000}
    out = g.run_guarded("poster", "sic_post_task", {"amountUsdc": "1"},
                        lambda: {"tx": TX, "receipt": _accept_receipt()}, pol,
                        expected=expected)
    assert out["tx"] == TX
    assert led.snapshot()["spent_base"] == 1_000_000

    # Forged receipt (wrong event signature) -> uncertain, never committed.
    led2 = g.BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    pol2 = g.GuardPolicy(allow_writes=True, has_key=True, budget=led2)
    bad = _accept_receipt()
    bad["logs"][0]["topics"][0] = event_topic(TASK_REFUNDED)
    g.run_guarded("poster", "sic_post_task", {"amountUsdc": "1"},
                  lambda: {"tx": TX, "receipt": bad}, pol2, expected=expected)
    assert led2.snapshot()["spent_base"] == 0
    assert led2.snapshot()["uncertain_exposure_base"] == 1_000_000

    # Explicit dryRun / descriptor result -> release.
    led3 = g.BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
    pol3 = g.GuardPolicy(allow_writes=True, has_key=True, budget=led3)
    g.run_guarded("poster", "sic_post_task", {"amountUsdc": "1"},
                  lambda: {"ok": True, "not_broadcast": True}, pol3)
    assert led3.snapshot()["reserved_base"] == 0
    assert led3.snapshot()["spent_base"] == 0


# ------------------------------------------------------------ 3. mainnet
def test_mainnet_authorized_false_rejected(monkeypatch):
    monkeypatch.setenv("SIC_MAINNET", "true")
    with pytest.raises(g.GuardError, match="mainnet_authorized=False"):
        g.assert_rpc_allowed("https://mainnet.base.org", mainnet_authorized=False)
    with pytest.raises(g.GuardError, match="mainnet_authorized=False"):
        g.guard_tool_call(
            "poster", "sic_post_task", {"amountUsdc": "1"},
            policy=g.GuardPolicy(allow_writes=True, has_key=True,
                                 mainnet_authorized=False,
                                 rpc_url="https://mainnet.base.org"))
    # Explicit authorization + env opt-in still works.
    assert g.guard_tool_call(
        "poster", "sic_post_task", {"amountUsdc": "1"},
        policy=g.GuardPolicy(allow_writes=True, has_key=True,
                             mainnet_authorized=True,
                             rpc_url="https://mainnet.base.org")).allowed
    # Adapters must pass the flag through.
    mod = _adapter("adapters/langchain/langchain_sic_tools.py", "lc_mainnet")
    with pytest.raises(g.GuardError, match="mainnet_authorized=False"):
        mod.build_langchain_tools(rpc_url="https://mainnet.base.org",
                                  policy=g.GuardPolicy(mainnet_authorized=False))


# ------------------------------------------------- 4/5. receipt forgery
def test_verify_settlement_rejects_forged_topic():
    # A forged topic0 that merely contains the task id hex must NOT pass.
    forged = _accept_receipt()
    forged["logs"][0]["topics"][0] = "0x" + "00" * 16 + format(7, "064x")
    r = g.verify_settlement({TX: forged}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7, "event": TASK_ACCEPTED})
    assert r.ok is False
    assert "no matching escrow event" in r.reason
    # The genuine event passes.
    good = g.verify_settlement({TX: _accept_receipt()}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7, "event": TASK_ACCEPTED,
        "amount_base": 1_000_000})
    assert good.ok is True


def test_verify_settlement_rejects_wrong_event_signature_and_amount():
    wrong_sig = _accept_receipt()
    wrong_sig["logs"][0]["topics"][0] = event_topic(TASK_REFUNDED)
    r = g.verify_settlement({TX: wrong_sig}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7, "event": TASK_ACCEPTED})
    assert r.ok is False
    # Wrong amount (data words do not add up to amount_base).
    bad_amt = _accept_receipt(worker_net=900_000, fee=5_000)
    r2 = g.verify_settlement({TX: bad_amt}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7, "event": TASK_ACCEPTED,
        "amount_base": 1_000_000})
    assert r2.ok is False
    assert "amounts" in r2.reason
    # Wrong task id in the indexed topic.
    bad_tid = _accept_receipt(task_id=8)
    r3 = g.verify_settlement({TX: bad_tid}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7, "event": TASK_ACCEPTED})
    assert r3.ok is False


# ------------------------------------------------------ 6. session reuse
FAKE_UPSTREAM = r'''
import asyncio, json, pathlib, sys
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

counter = pathlib.Path(sys.argv[1])
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))

TOOLS = ["sic_config", "sic_quote", "sic_list_tasks", "sic_read_task",
         "sic_preview_resolve", "sic_post_task", "sic_assign_worker", "sic_claim",
         "sic_submit", "sic_accept", "sic_finalize", "sic_dispute", "sic_resolve",
         "sic_refund", "sic_cancel"]
server = Server("fake-sic")

@server.list_tools()
async def list_tools():
    return [Tool(name=t, description="fake " + t, inputSchema={"type": "object"})
            for t in TOOLS]

@server.call_tool()
async def call_tool(name, arguments):
    return [TextContent(type="text", text=json.dumps({"ok": True, "tool": name}))]

async def main():
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options())

asyncio.run(main())
'''


def test_proxy_reuses_upstream_session(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    fake = tmp_path / "fake_upstream.py"
    fake.write_text(FAKE_UPSTREAM)
    counter = tmp_path / "spawns.txt"
    env = {**os.environ,
           "SIC_GUARDRAILS_UPSTREAM_CMD": sys.executable,
           "SIC_GUARDRAILS_UPSTREAM_ARGS": f"{fake} {counter}",
           "SIC_RPC_URL": "http://127.0.0.1:18545"}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "sic_guardrails_mcp", "--role", "observer"], env=env)

    async def go():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            t1 = (await s.list_tools()).tools
            t2 = (await s.list_tools()).tools
            assert len(t1) == 15 and len(t2) == 15
            res = await s.call_tool("sic_config", {})
            assert '"ok": true' in res.content[0].text

    asyncio.run(go())
    # The upstream child was spawned exactly once across 3 requests.
    assert counter.read_text() == "1"


# ----------------------------------- real Anvil: --allow-writes broadcasts
def _foundry_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    cand = Path.home() / ".foundry" / "bin" / name
    return str(cand) if cand.exists() else None


def _sic_repo() -> Path | None:
    for cand in (os.getenv("SIC_REPO"), ROOT.parent / "sic-escrow", ROOT / ".verify-sic-upstream"):
        if cand and (Path(cand) / "script" / "DeployLocal.s.sol").exists():
            return Path(cand)
    return None


def _rpc_call(rpc: str, method: str, params: list):
    req = urllib.request.Request(
        rpc, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                              "params": params}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())["result"]


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _parse_tool_text(text: str) -> dict:
    try:
        return json.loads(text)
    except Exception:
        import re
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


@pytest.mark.skipif(
    _foundry_bin("anvil") is None or _foundry_bin("forge") is None or _sic_repo() is None,
    reason="local Anvil/forge or the pinned SIC repo is unavailable")
def test_proxy_allow_writes_real_anvil_accepted(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    repo = _sic_repo()
    anvil = _foundry_bin("anvil")
    forge = _foundry_bin("forge")
    port = _free_port()
    rpc = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [anvil, "--host", "127.0.0.1", "--port", str(port), "--chain-id", "31337", "--silent"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if int(_rpc_call(rpc, "eth_chainId", []), 16) in (31337, 1337):
                    break
            except Exception:
                time.sleep(0.1)
        else:
            pytest.skip("anvil did not start")
        deployer = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
        env = {**os.environ, "PRIVATE_KEY": deployer,
               "PATH": f"{Path.home()}/.foundry/bin:{os.getenv('PATH', '')}"}
        subprocess.run(
            [forge, "script", "script/DeployLocal.s.sol:DeployLocal",
             "--rpc-url", rpc, "--broadcast", "--non-interactive"],
            cwd=repo, env=env, capture_output=True, text=True, check=True, timeout=300)
        data = json.loads((repo / "broadcast/DeployLocal.s.sol/31337/run-latest.json").read_text())
        creates = [t for t in data.get("transactions", []) if t.get("transactionType") == "CREATE"]
        usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
        escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")

        poster_key = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
        worker_key = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
        base_env = {**os.environ, "SIC_RPC_URL": rpc, "SIC_ESCROW_ADDRESS": escrow,
                    "SIC_USDC_ADDRESS": usdc, "SIC_MCP_ALLOW_WRITES": "true",
                    "SIC_MAINNET": ""}

        def params(role: str, key: str):
            return StdioServerParameters(
                command=sys.executable,
                args=["-m", "sic_guardrails_mcp", "--role", role, "--allow-writes",
                      "--rpc-url", rpc],
                env={**base_env, "SIC_PRIVATE_KEY": key})

        async def flow():
            async with stdio_client(params("poster", poster_key)) as (pr, pw), \
                    ClientSession(pr, pw) as ps, \
                    stdio_client(params("worker", worker_key)) as (wr, ww), \
                    ClientSession(wr, ww) as ws:
                await ps.initialize()
                await ws.initialize()
                p = _parse_tool_text((await ps.call_tool(
                    "sic_post_task", {"amountUsdc": "1", "inSeconds": "86400",
                                      "spec": "audit regression test"})).content[0].text)
                task_id = p["taskId"]
                c = _parse_tool_text((await ws.call_tool(
                    "sic_claim", {"taskId": str(task_id)})).content[0].text)
                assert c.get("tx"), c
                s = _parse_tool_text((await ws.call_tool(
                    "sic_submit", {"taskId": str(task_id), "result": "done"})).content[0].text)
                assert s.get("tx"), s
                a = _parse_tool_text((await ps.call_tool(
                    "sic_accept", {"taskId": str(task_id)})).content[0].text)
                assert a.get("tx"), a
                rt = _parse_tool_text((await ps.call_tool(
                    "sic_read_task", {"taskId": str(task_id)})).content[0].text)
                return task_id, a, rt

        _task_id, accept, read_task = asyncio.run(flow())
        assert accept.get("status") == "Accepted"
        assert read_task.get("statusName") == "Accepted" or read_task.get("status") == "Accepted"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
