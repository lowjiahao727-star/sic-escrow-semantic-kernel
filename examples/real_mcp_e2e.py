#!/usr/bin/env python3
"""REAL MCP stdio end-to-end test (no mock, no SK wrapper).

Starts a local Anvil, deploys SIC via the official flow, then launches the REAL
``sic-escrow-mcp@0.1.0`` npm package over stdio with the MCP Python SDK and:
  1. performs JSON-RPC initialize,
  2. tools/list (15 tools),
  3. tools/call for the full poster/worker lifecycle (post→claim→submit→accept),
  4. records TRUE wire-level JSON-RPC frames at the stdio transport boundary
     (raw bytes before SDK parsing) plus SDK-level decoded objects separately,
  5. records every tx hash and verifies on-chain balances with read-only RPC.

Modes: LOCAL REAL MCP (default). MAINNET is never contacted. No real keys.
Output: verification-report/ultimate/real-mcp-e2e.json

Run: python3 examples/real_mcp_e2e.py
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from sic_semantic_kernel.wire_capture import WireCapture, capturing_stdio_client, validate_wire_capture  # noqa: E402

from sic_semantic_kernel.onchain import chain_id, usdc_balance, receipt_status  # noqa: E402
from sic_semantic_kernel.version import PINNED_MCP_VERSION, MCP_NPX_ARGS  # noqa: E402

SIC_ROOT = pathlib.Path(os.getenv("SIC_REPO", str(ROOT.parent / "sic-escrow")))
PORT = int(os.getenv("E2E_PORT", "18551"))
RPC = f"http://127.0.0.1:{PORT}"
DEPLOYER = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
POSTER = "0x90F79bf6EB2c4f870365E785982E1f101E93b906"
WORKER = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"
TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
AMOUNT_USDC = "5"
EXPECTED_AMOUNT = 5_000_000
EXPECTED_FEE = 25_000       # 50 bps of 5 USDC
EXPECTED_NET = 4_975_000


def _anvil_bin() -> str:
    import shutil
    return shutil.which("anvil") or str(pathlib.Path.home() / ".foundry/bin/anvil")


def wait_ready() -> None:
    for _ in range(100):
        try:
            cid = chain_id(RPC)
            if cid != 31337:
                raise RuntimeError(f"refuse non-local chain {cid}")
            return
        except RuntimeError:
            raise
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Anvil not ready")


def deploy() -> tuple[str, str]:
    env = {**os.environ, "PRIVATE_KEY": DEPLOYER,
           "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"}
    subprocess.run(["forge", "script", "script/DeployLocal.s.sol:DeployLocal",
                    "--rpc-url", RPC, "--broadcast", "--non-interactive"],
                   cwd=SIC_ROOT, env=env, capture_output=True, text=True, check=True, timeout=180)
    data = json.loads((SIC_ROOT / "broadcast/DeployLocal.s.sol/31337/run-latest.json").read_text())
    creates = [t for t in data.get("transactions", []) if t.get("transactionType") == "CREATE"]
    usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
    escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")
    return usdc, escrow


def _rpc(method: str, params: list) -> Any:
    import urllib.request
    req = urllib.request.Request(RPC, data=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())["result"]


@dataclass
class RawCapture:
    """SDK-level decoded objects (NOT wire frames). Kept for backwards compat."""
    frames: list[dict] = field(default_factory=list)

    def record(self, direction: str, obj: Any):
        """Record SDK-level decoded objects (not raw wire bytes)."""
        try:
            text = obj.decode() if isinstance(obj, bytes) else str(obj)
            parsed = json.loads(text)
        except Exception:
            parsed = {"raw": str(obj)[:500]}
        self.frames.append({"direction": direction, "ts": time.time(), "message": parsed})


async def run_lifecycle(usdc: str, escrow: str, capture: RawCapture, wire: WireCapture) -> dict:
    """Run the full lifecycle through the REAL MCP server over stdio."""
    results: dict[str, Any] = {"steps": [], "tx_hashes": [],
                               "decoded_objects": capture.frames}
    env = {
        "SIC_RPC_URL": RPC, "SIC_ESCROW_ADDRESS": escrow, "SIC_USDC_ADDRESS": usdc,
        "SIC_MCP_ALLOW_WRITES": "true", "SIC_MCP_MAX_TASK_USDC": "10",
    }
    # Two separate sessions: poster signer and worker signer (MCP = one key/process).
    async def one_session(key: str, calls: list[tuple[str, dict]], label: str) -> list[dict]:
        env2 = {**env, "SIC_PRIVATE_KEY": key}
        params = StdioServerParameters(command="npx", args=list(MCP_NPX_ARGS), env=env2)
        out = []
        async with capturing_stdio_client(params, wire) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                capture.record(f"{label}:initialize-response", init)
                tools = await session.list_tools()
                capture.record(f"{label}:tools-list-response", tools)
                names = [t.name for t in tools.tools]
                if label == "poster" and not results.get("tool_names"):
                    results["tool_names"] = names
                for name, args in calls:
                    resp = await session.call_tool(name, arguments=args)
                    capture.record(f"{label}:tools-call:{name}-request", args)
                    capture.record(f"{label}:tools-call:{name}-response", resp)
                    text = "".join(getattr(c, "text", "") for c in resp.content)
                    out.append({"tool": name, "arguments": args, "response": text[:1500]})
        return out

    before = {"poster": usdc_balance(RPC, usdc, POSTER), "worker": usdc_balance(RPC, usdc, WORKER),
              "treasury": usdc_balance(RPC, usdc, TREASURY), "escrow": usdc_balance(RPC, usdc, escrow)}
    poster_calls = [
        ("sic_post_task", {"amountUsdc": AMOUNT_USDC, "inSeconds": "86400", "spec": "REAL MCP stdio E2E task"}),
    ]
    p1 = await one_session(POSTER_KEY, poster_calls, "poster")
    posted = json.loads(p1[0]["response"])
    task_id = str(posted["taskId"])
    results["tx_hashes"].append({"step": "post", "hash": posted.get("tx")})
    results["steps"].append(p1[0])

    worker_calls = [
        ("sic_claim", {"taskId": task_id}),
        ("sic_submit", {"taskId": task_id, "result": "REAL MCP stdio E2E result verified."}),
    ]
    w = await one_session(WORKER_KEY, worker_calls, "worker")
    for step in w:
        data = json.loads(step["response"])
        results["tx_hashes"].append({"step": step["tool"], "hash": data.get("tx")})
        results["steps"].append(step)

    poster_calls2 = [("sic_accept", {"taskId": task_id})]
    p2 = await one_session(POSTER_KEY, poster_calls2, "poster-accept")
    accepted = json.loads(p2[0]["response"])
    results["tx_hashes"].append({"step": "accept", "hash": accepted.get("tx")})
    results["steps"].append(p2[0])

    after = {"poster": usdc_balance(RPC, usdc, POSTER), "worker": usdc_balance(RPC, usdc, WORKER),
             "treasury": usdc_balance(RPC, usdc, TREASURY), "escrow": usdc_balance(RPC, usdc, escrow)}
    results["balances"] = {"before": before, "after": after}
    # Verify receipts for every tx hash.
    hashes = [x["hash"] for x in results["tx_hashes"] if x.get("hash")]
    results["receipts"] = {h: receipt_status(RPC, h) for h in hashes}
    results["task_id"] = task_id
    results["status"] = accepted.get("status")
    results["wire_validation"] = validate_wire_capture(wire.dump())
    results["checks"] = {
        "initialize_and_list_tools": len(results.get("tool_names", [])) == 15,
        "wire_capture_valid": all(results["wire_validation"][k] for k in
            ("initialize_present","tools_list_present","tools_call_present","both_directions","jsonrpc_ids_present")),
        "four_tx_recorded": len(hashes) == 4,
        "all_receipts_success": all(results["receipts"].values()),
        "status_accepted": accepted.get("status") == "Accepted",
        "poster_spent_exact": before["poster"] - after["poster"] == EXPECTED_AMOUNT,
        "worker_paid_net": after["worker"] - before["worker"] == EXPECTED_NET,
        "treasury_fee": after["treasury"] - before["treasury"] == EXPECTED_FEE,
        "escrow_drained": after["escrow"] == 0,
    }
    results["passed"] = all(results["checks"].values())
    return results


def main() -> int:
    out_dir = ROOT / "verification-report" / "ultimate"
    out_dir.mkdir(parents=True, exist_ok=True)
    anvil = subprocess.Popen([_anvil_bin(), "--host", "127.0.0.1", "--port", str(PORT),
                              "--chain-id", "31337", "--silent"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_ready()
        usdc, escrow = deploy()
        print(f"REAL MCP stdio E2E | chain {chain_id(RPC)} | usdc {usdc} | escrow {escrow}")
        capture = RawCapture()
        wire = WireCapture()
        data = asyncio.run(run_lifecycle(usdc, escrow, capture, wire))
        data["wire_frames"] = wire.dump()
        data["evidence_layers"] = {
            "wire_frames": "TRUE stdio wire bytes (pre-parse / pre-send), with jsonrpc id/method",
            "decoded_objects": "SDK-level decoded objects (not wire evidence)",
        }
        data["mode"] = "LOCAL REAL MCP (npx sic-escrow-mcp@%s over stdio)" % PINNED_MCP_VERSION
        data["mcp_args"] = MCP_NPX_ARGS
        data["network"] = "local-anvil-31337 (no mainnet)"
        (out_dir / "real-mcp-e2e.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        print("checks:", json.dumps(data["checks"], indent=2))
        print("tx hashes:", json.dumps(data["tx_hashes"], indent=2))
        print("REAL_MCP_E2E:", "PASS" if data["passed"] else "FAIL")
        return 0 if data["passed"] else 1
    finally:
        anvil.terminate()
        try:
            anvil.wait(timeout=10)
        except subprocess.TimeoutExpired:
            anvil.kill()


if __name__ == "__main__":
    raise SystemExit(main())
