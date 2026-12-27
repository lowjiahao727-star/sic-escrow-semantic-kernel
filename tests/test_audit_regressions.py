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
def test_adapters_budget_leak_1001_calls(monkeypatch, tmp_path):
    """1001 adapter calls that broadcast nothing must not lock the budget."""
    from sic_guardrails import BudgetLedger, GuardPolicy

    def fake_mcp(*_a, **_k):
        return {"status": "ok"}  # no tx -> not broadcast -> release

    for label, path, builder in (
        ("langchain", "adapters/langchain/langchain_sic_tools.py", "build_langchain_tools"),
        ("crewai", "adapters/crewai/crewai_sic_tools.py", "build_crewai_tools"),
    ):
        led = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=1_000_000)
        pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
        mod = _adapter(path, f"{label}_leak")
        monkeypatch.setattr(mod, "call_mcp_tool", fake_mcp)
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
    monkeypatch.setattr(mod, "call_mcp_tool", fake_mcp)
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
import asyncio, json, os, pathlib, sys
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

counter = pathlib.Path(sys.argv[1])
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))
if len(sys.argv) > 2:
    pathlib.Path(sys.argv[2]).write_text(json.dumps({
        "SIC_MCP_ALLOW_WRITES": os.environ.get("SIC_MCP_ALLOW_WRITES", ""),
        "has_private_key": "SIC_PRIVATE_KEY" in os.environ,
        "dummy_secret": os.environ.get("DUMMY_SECRET", ""),
    }))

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
           "SIC_GUARDRAILS_JOURNAL": str(tmp_path / "budget.jsonl"),
           "SIC_GUARDRAILS_JOURNAL_KEY": "k" * 40,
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


def test_proxy_forces_child_allow_writes_from_cli(tmp_path):
    """--allow-writes on the CLI overrides an inherited SIC_MCP_ALLOW_WRITES=false."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    fake = tmp_path / "fake_upstream.py"
    fake.write_text(FAKE_UPSTREAM)
    counter = tmp_path / "spawns.txt"
    envfile = tmp_path / "child_env.txt"
    env = {**os.environ,
           "SIC_GUARDRAILS_UPSTREAM_CMD": sys.executable,
           "SIC_GUARDRAILS_UPSTREAM_ARGS": f"{fake} {counter} {envfile}",
           "SIC_GUARDRAILS_JOURNAL": str(tmp_path / "budget.jsonl"),
           "SIC_GUARDRAILS_JOURNAL_KEY": "k" * 40,
           "SIC_RPC_URL": "http://127.0.0.1:18545",
           "SIC_MCP_ALLOW_WRITES": "false",
           "SIC_PRIVATE_KEY": "0x" + "11" * 32}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "sic_guardrails_mcp", "--role", "poster", "--allow-writes"], env=env)

    async def go():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool("sic_config", {})
            assert res.isError is False

    asyncio.run(go())
    assert json.loads(envfile.read_text())["SIC_MCP_ALLOW_WRITES"] == "true"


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


POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"


def _start_anvil():
    """Start a local Anvil and deploy SIC; returns (proc, rpc, usdc, escrow)."""
    repo = _sic_repo()
    anvil = _foundry_bin("anvil")
    forge = _foundry_bin("forge")
    port = _free_port()
    rpc = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [anvil, "--host", "127.0.0.1", "--port", str(port), "--chain-id", "31337", "--silent"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            if int(_rpc_call(rpc, "eth_chainId", []), 16) in (31337, 1337):
                break
        except Exception:
            time.sleep(0.1)
    else:
        proc.terminate()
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
    return proc, rpc, usdc, escrow


def test_verify_settlement_requires_event_signature_when_task_given():
    """Forged topic0 + task_id (no event) must be refused, not default-passed."""
    forged = _accept_receipt()
    forged["logs"][0]["topics"][0] = "0x" + "00" * 16 + format(7, "064x")
    r = g.verify_settlement({TX: forged}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7})
    assert r.ok is False
    assert "settlement event signature required" in r.reason
    # Even a genuine receipt is refused without an explicit event when task_id is given.
    r2 = g.verify_settlement({TX: _accept_receipt()}, expected={
        "tx_hash": TX, "escrow": ESCROW, "task_id": 7})
    assert r2.ok is False and "settlement event signature required" in r2.reason
    # Without event and without task/amount the default 5-event whitelist applies:
    # a genuine TaskAccepted passes, an arbitrary topic0 fails.
    assert g.verify_settlement({TX: _accept_receipt()}, expected={
        "tx_hash": TX, "escrow": ESCROW}).ok is True
    bad = _accept_receipt()
    bad["logs"][0]["topics"][0] = "0x" + "ff" * 32
    assert g.verify_settlement({TX: bad}, expected={
        "tx_hash": TX, "escrow": ESCROW}).ok is False


def test_guard_tool_call_rejects_amount_and_amountusdc_together():
    with pytest.raises(ValueError, match="not both"):
        g.guard_tool_call("poster", "sic_post_task",
                          {"amount": "1000000", "amountUsdc": "1"},
                          policy=g.GuardPolicy(allow_writes=True, has_key=True))


def test_usdc_to_base_rejects_scientific_notation():
    from sic_guardrails.tools_helpers import usdc_to_base

    for bad in ("1e3", "1E3", "+1", " 1", "1.1234567", "1,0", "-1"):
        with pytest.raises(ValueError):
            usdc_to_base(bad)
    assert usdc_to_base("1") == 1_000_000
    assert usdc_to_base("0.5") == 500_000
    assert usdc_to_base("1.123456") == 1_123_456


def test_mainnet_authorized_false_via_env_rpc(monkeypatch):
    monkeypatch.setenv("SIC_MAINNET", "true")
    monkeypatch.setenv("SIC_RPC_URL", "https://mainnet.base.org")
    with pytest.raises(g.GuardError, match="mainnet_authorized=False"):
        g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1"},
                          policy=g.GuardPolicy(allow_writes=True, has_key=True,
                                               mainnet_authorized=False))
    # local env RPC passes with the default (False) policy flag
    monkeypatch.setenv("SIC_RPC_URL", "http://127.0.0.1:18545")
    assert g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1"},
                             policy=g.GuardPolicy(allow_writes=True, has_key=True)).allowed


@pytest.mark.skipif(
    _foundry_bin("anvil") is None or _foundry_bin("forge") is None or _sic_repo() is None,
    reason="local Anvil/forge or the pinned SIC repo is unavailable")
def test_adapter_real_anvil_flow_commits_budget():
    """Adapters really execute MCP over stdio; budget spent increases exactly."""
    from sic_guardrails import BudgetLedger, GuardPolicy

    proc, rpc, usdc, escrow = _start_anvil()
    try:
        mod = _adapter("adapters/langchain/langchain_sic_tools.py", "lc_real_flow")
        led = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=10_000_000)
        pol = GuardPolicy(allow_writes=True, has_key=True, budget=led, rpc_url=rpc)
        poster = {t["name"]: t for t in mod.build_langchain_tools(
            policy=pol, role="poster", rpc_url=rpc, escrow=escrow, usdc=usdc,
            private_key=POSTER_KEY)}
        worker = {t["name"]: t for t in mod.build_langchain_tools(
            policy=pol, role="worker", rpc_url=rpc, escrow=escrow, usdc=usdc,
            private_key=WORKER_KEY)}
        p = poster["sic_post_task"]["func"](
            amountUsdc="1", inSeconds="86400", spec="adapter real flow")
        assert p["ok"] is True and p.get("tx"), p
        assert p.get("dryRun") is False
        assert led.snapshot()["spent_base"] == 1_000_000
        tid = p["taskId"]
        c = worker["sic_claim"]["func"](taskId=str(tid))
        assert c["ok"] is True and c.get("tx"), c
        sub = worker["sic_submit"]["func"](taskId=str(tid), result="done")
        assert sub["ok"] is True and sub.get("tx"), sub
        a = poster["sic_accept"]["func"](taskId=str(tid))
        assert a["ok"] is True and a.get("tx"), a
        assert a.get("status") == "Accepted"
        rt = poster["sic_read_task"]["func"](taskId=str(tid))
        assert rt["ok"] is True
        assert rt.get("statusName") == "Accepted" or rt.get("status") == "Accepted"
        assert led.snapshot()["spent_base"] == 2_000_000  # post + authoritative settlement amount
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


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
                    "SIC_GUARDRAILS_JOURNAL": str(tmp_path / "budget.jsonl"),
                    "SIC_GUARDRAILS_JOURNAL_KEY": "k" * 40,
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
                assert p.get("dryRun") is False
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


# ==================== 0.2.2 residual audit regressions ====================

def test_proxy_budget_spent_exact_and_uncertain_zero(monkeypatch, tmp_path):
    """run_guarded_async settles a verified post_task receipt: spent=5 USDC, uncertain=0.

    Proves the coroutine bug is fixed (a coroutine passed to sync run_guarded
    would be classified as non-dict -> uncertain, spent_base=0).
    """
    from sic_guardrails import BudgetLedger, GuardPolicy, run_guarded_async

    led = BudgetLedger(max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
    pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
    receipt = {
        "transactionHash": TX, "status": "0x1", "to": ESCROW,
        "logs": [{"address": ESCROW,
                  "topics": [event_topic("TaskPosted(uint256,address,uint256,uint64,bytes32,uint16)"),
                             _task_topic(7), "0x" + "33" * 32],
                  "data": "0x" + format(5_000_000, "064x") + format(86400, "064x")
                          + "0x" + "44" * 32 + format(50, "064x")}]}

    async def forward():
        return {"tx": TX, "dryRun": False, "taskId": "7"}

    result = asyncio.run(run_guarded_async(
        "poster", "sic_post_task", {"amount": "5000000", "inSeconds": "86400",
                                     "spec": "proxy budget exact"},
        forward, pol,
        expected={"rpc_url": "http://127.0.0.1:18545", "receipt_fetcher": lambda _u, _t: receipt,
                  "escrow": ESCROW, "event": "TaskPosted(uint256,address,uint256,uint64,bytes32,uint16)",
                  "task_id": 7}))
    assert result["tx"] == TX
    snap = led.snapshot()
    assert snap["spent_base"] == 5_000_000
    assert snap["uncertain_exposure_base"] == 0
    assert snap["reserved_base"] == 0


def test_proxy_persistent_budget_survives_restart(tmp_path):
    """Two consecutive 3 USDC tasks under per-tx=5, total=10; ledger survives restart."""
    from sic_guardrails import PersistentBudgetLedger

    journal = tmp_path / "budget.jsonl"
    key = "k" * 40
    led1 = PersistentBudgetLedger(journal_path=journal, key=key,
                                  max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
    r1 = led1.reserve("poster", "sic_post_task", 3_000_000)
    led1.commit(r1)
    r2 = led1.reserve("poster", "sic_post_task", 3_000_000)
    led1.commit(r2)
    assert led1.snapshot()["spent_base"] == 6_000_000

    # Fresh process/ledger instance reading the same journal.
    led2 = PersistentBudgetLedger(journal_path=journal, key=key,
                                  max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
    assert led2.snapshot()["spent_base"] == 6_000_000
    # 5 USDC now exceeds the 10 USDC cumulative cap (6 + 5 > 10).
    with pytest.raises(g.BudgetError):
        led2.reserve("poster", "sic_post_task", 5_000_000)
    # 3 USDC still fits (6 + 3 <= 10) -> per-tx cap is independent of cumulative.
    r3 = led2.reserve("poster", "sic_post_task", 3_000_000)
    led2.commit(r3)
    assert led2.snapshot()["spent_base"] == 9_000_000
    # A fresh proxy restart with the same journal still sees 9 USDC spent.
    led3 = PersistentBudgetLedger(journal_path=journal, key=key,
                                  max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
    assert led3.snapshot()["spent_base"] == 9_000_000
    with pytest.raises(g.BudgetError):
        led3.reserve("poster", "sic_post_task", 2_000_000)


def test_amount_and_amountusdc_type_rules():
    for bad in ({"amount": "1000000", "amountUsdc": "1"},
                {"amount": 1000000},
                {"amount": 1000000.0},
                {"amount": "01000000"},
                {"amountUsdc": 1},
                {"amountUsdc": 0.5},
                {"amountUsdc": "1e3"},
                {"amountUsdc": True}):
        with pytest.raises(ValueError):
            g.guard_tool_call("poster", "sic_post_task", bad,
                              policy=g.GuardPolicy(allow_writes=True, has_key=True))
    assert g.guard_tool_call("poster", "sic_post_task", {"amount": "1000000"},
                             policy=g.GuardPolicy(allow_writes=True, has_key=True)).allowed
    assert g.guard_tool_call("poster", "sic_post_task", {"amountUsdc": "1.5"},
                             policy=g.GuardPolicy(allow_writes=True, has_key=True)).allowed


def test_mcp_call_env_whitelist_and_role_key_isolation(monkeypatch):
    """Host env vars never reach the child; observer never gets SIC_PRIVATE_KEY."""
    from sic_guardrails.mcp_call import _build_env

    key = "0x" + "11" * 32
    monkeypatch.setenv("DUMMY_SECRET", "abc123")
    monkeypatch.setenv("SIC_PRIVATE_KEY", key)

    observer_env = _build_env(rpc_url="http://127.0.0.1:18545", escrow=ESCROW,
                              usdc=None, private_key=key, allow_writes=True,
                              role="observer")
    assert "DUMMY_SECRET" not in observer_env
    assert "SIC_PRIVATE_KEY" not in observer_env
    assert observer_env["SIC_MCP_ALLOW_WRITES"] == "true"

    poster_env = _build_env(rpc_url="http://127.0.0.1:18545", escrow=ESCROW,
                            usdc=None, private_key=key, allow_writes=True,
                            role="poster")
    assert "DUMMY_SECRET" not in poster_env
    assert poster_env["SIC_PRIVATE_KEY"] == key

    readonly_env = _build_env(rpc_url="http://127.0.0.1:18545", escrow=ESCROW,
                              usdc=None, private_key=key, allow_writes=False,
                              role="poster")
    assert "SIC_PRIVATE_KEY" not in readonly_env


def test_proxy_observer_no_key_and_no_host_env(tmp_path):
    """The real proxy process never forwards the shell's key to an observer child."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    fake = tmp_path / "fake_upstream.py"
    fake.write_text(FAKE_UPSTREAM)
    counter = tmp_path / "spawns.txt"
    envfile = tmp_path / "child_env.txt"
    env = {**os.environ,
           "SIC_GUARDRAILS_UPSTREAM_CMD": sys.executable,
           "SIC_GUARDRAILS_UPSTREAM_ARGS": f"{fake} {counter} {envfile}",
           "SIC_GUARDRAILS_JOURNAL": str(tmp_path / "budget.jsonl"),
           "SIC_GUARDRAILS_JOURNAL_KEY": "k" * 40,
           "SIC_RPC_URL": "http://127.0.0.1:18545",
           "DUMMY_SECRET": "abc123",
           "SIC_PRIVATE_KEY": "0x" + "11" * 32}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "sic_guardrails_mcp", "--role", "observer"], env=env)

    async def go():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            assert (await s.call_tool("sic_config", {})).isError is False

    asyncio.run(go())
    child = json.loads(envfile.read_text())
    assert child["has_private_key"] is False
    assert child["dummy_secret"] == ""


def test_run_guarded_without_expected_commits_post_and_claim():
    """Tool-aware event derivation prevents false uncertain for post_task/claim."""
    from sic_guardrails import BudgetLedger, GuardPolicy

    post_receipt = {
        "transactionHash": TX, "status": "0x1", "to": ESCROW,
        "logs": [{"address": ESCROW,
                  "topics": [event_topic("TaskPosted(uint256,address,uint256,uint64,bytes32,uint16)"),
                             _task_topic(7), "0x" + "33" * 32],
                  "data": "0x" + format(1_000_000, "064x") + format(86400, "064x")
                          + "0x" + "44" * 32 + format(50, "064x")}]}
    claim_receipt = {
        "transactionHash": TX, "status": "0x1", "to": ESCROW,
        "logs": [{"address": ESCROW,
                  "topics": [event_topic("TaskClaimed(uint256,address)"),
                             _task_topic(7), "0x" + "55" * 32],
                  "data": "0x"}]}
    led = BudgetLedger(max_per_tx_base=1_000_000, max_cumulative_base=2_000_000)
    pol = GuardPolicy(allow_writes=True, has_key=True, budget=led)
    exp = {"rpc_url": "http://127.0.0.1:18545", "escrow": ESCROW,
           "receipt_fetcher": lambda _u, _t: post_receipt}
    g.run_guarded("poster", "sic_post_task", {"amount": "1000000", "inSeconds": "86400",
                                              "spec": "auto event"},
                  lambda: {"tx": TX, "dryRun": False}, pol, expected=exp)
    assert led.snapshot()["spent_base"] == 1_000_000
    assert led.snapshot()["uncertain_exposure_base"] == 0

    exp["receipt_fetcher"] = lambda _u, _t: claim_receipt
    g.run_guarded("worker", "sic_claim", {"taskId": "7"},
                  lambda: {"tx": TX, "dryRun": False}, pol, expected=exp)
    assert led.snapshot()["spent_base"] == 1_000_000
    assert led.snapshot()["uncertain_exposure_base"] == 0


def test_guard_policy_approval_token_respected(monkeypatch):
    """GuardPolicy.approval_token is used when approval_token is absent from args."""
    from sic_guardrails import ApprovalManager

    mgr = ApprovalManager(secret="k" * 40)
    tok = mgr.issue("sic_post_task", {"amount": "1000000"})
    pol = g.GuardPolicy(allow_writes=True, has_key=True,
                        approval_required=True, approval_manager=mgr,
                        approval_token=tok, approval_signing_key="k" * 40)
    assert g.guard_tool_call("poster", "sic_post_task",
                             {"amount": "1000000"}, policy=pol).allowed


def test_adapter_error_redacts_private_key(monkeypatch):
    key = "0x" + "1234567890abcdef" * 4
    mod = _adapter("adapters/langchain/langchain_sic_tools.py", "lc_redact")

    def boom(*_a, **_k):
        raise RuntimeError(f"upstream failed with key {key}")

    monkeypatch.setattr(mod, "call_mcp_tool", boom)
    tools = {t["name"]: t for t in mod.build_langchain_tools(
        policy=g.GuardPolicy(allow_writes=True, has_key=True),
        private_key=key, escrow=ESCROW, usdc=None)}
    r = tools["sic_post_task"]["func"](amount="1000000")
    assert r["ok"] is False
    assert key not in r["error"]
    assert "[REDACTED]" in r["error"]


@pytest.mark.skipif(
    _foundry_bin("anvil") is None or _foundry_bin("forge") is None or _sic_repo() is None,
    reason="local Anvil/forge or the pinned SIC repo is unavailable")
def test_proxy_real_anvil_budget_spent_exact(tmp_path):
    """Proxy --allow-writes on local Anvil: 5 USDC post_task -> spent_base=5_000_000, uncertain=0."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from sic_guardrails import PersistentBudgetLedger

    proc, rpc, usdc, escrow = _start_anvil()
    journal = tmp_path / "proxy-budget.jsonl"
    key = "k" * 40
    env = {**os.environ, "SIC_RPC_URL": rpc, "SIC_ESCROW_ADDRESS": escrow,
           "SIC_USDC_ADDRESS": usdc, "SIC_MCP_ALLOW_WRITES": "true",
           "SIC_PRIVATE_KEY": POSTER_KEY, "SIC_MAINNET": "",
           "SIC_GUARDRAILS_JOURNAL": str(journal),
           "SIC_GUARDRAILS_JOURNAL_KEY": key,
           "SIC_MCP_MAX_TASK_USDC": "5",
           "SIC_GUARDRAILS_MAX_TOTAL_USDC": "10"}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "sic_guardrails_mcp", "--role", "poster", "--allow-writes",
              "--rpc-url", rpc], env=env)
    try:
        async def go():
            async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
                await s.initialize()
                res = await s.call_tool("sic_post_task", {
                    "amount": "5000000", "inSeconds": "86400",
                    "spec": "proxy exact spent verification"})
                return res
        res = asyncio.run(go())
        assert res.isError is False
        data = _parse_tool_text(res.content[0].text)
        assert data.get("dryRun") is False and data.get("tx"), data
        tid = data["taskId"]
        # Read the task through the guarded proxy to prove it really exists on chain.
        async def read_back():
            async with stdio_client(params) as (r2, w2), ClientSession(r2, w2) as s2:
                await s2.initialize()
                return await s2.call_tool("sic_read_task", {"taskId": str(tid)})
        rt = asyncio.run(read_back())
        assert rt.isError is False
        task = _parse_tool_text(rt.content[0].text)
        assert str(task.get("amount")) == "5000000", task
        led = PersistentBudgetLedger(journal_path=journal, key=key,
                                     max_per_tx_base=5_000_000, max_cumulative_base=10_000_000)
        snap = led.snapshot()
        assert snap["spent_base"] == 5_000_000
        assert snap["uncertain_exposure_base"] == 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
