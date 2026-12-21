#!/usr/bin/env python3
"""One-command, runnable two-agent demo for the SIC Semantic Kernel integration.

Dry-run by default: signs nothing, sends nothing. With --execute it starts a
local Anvil (reusing SIC's own DeployLocal.s.sol), runs the published
sic-escrow-mcp tools through the Semantic Kernel plugin, and settles a real
two-agent task through the SIC SDK. Every balance delta and task status is
asserted; the script exits non-zero on any mismatch.

Public Anvil development keys only. Refuses any chain id other than 31337/1337.
"""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from pathlib import Path
import json
import os
import pathlib
import shutil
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
PORT = int(os.getenv("SIC_DEMO_PORT", "18545"))
RPC = f"http://127.0.0.1:{PORT}"

sys.path.insert(0, str(ROOT))
from sic_semantic_kernel import SicSemanticKernelPlugin  # noqa: E402

FEE_BPS = 50
AMOUNT = 100_000_000  # 100 USDC, base units
EXPECTED_FEE = AMOUNT * FEE_BPS // 10_000
EXPECTED_WORKER = AMOUNT - EXPECTED_FEE
SPEC = "Write a two-sentence status report on the SIC escrow."
RESULT = (
    "SIC locks USDC until the poster accepts. On acceptance the worker is paid "
    "the amount minus a 0.50% protocol fee."
)


def run(cmd: list[str], *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        cmd,
        cwd=SIC_ROOT,
        capture_output=capture,
        text=True,
        env={**os.environ, "PATH": f"{pathlib.Path.home()}/.foundry/bin:{os.getenv('PATH','')}"},
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"command failed ({' '.join(cmd)}):\n{result.stdout}\n{result.stderr}")
    return result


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
            rpc_call("eth_chainId", [])
            return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("Anvil did not become ready")


def read_broadcast() -> tuple[str, str]:
    f = SIC_ROOT / "broadcast" / "DeployLocal.s.sol" / "31337" / "run-latest.json"
    data = json.loads(f.read_text())
    creates = [t for t in data.get("transactions", []) if t.get("transactionType") == "CREATE"]
    usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
    escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")
    return usdc, escrow


async def sk_read_only_demo(usdc: str, escrow: str) -> list[str]:
    """Drive the SK plugin against the local SIC MCP server (read-only)."""
    env = {
        "SIC_RPC_URL": RPC,
        "SIC_ESCROW_ADDRESS": escrow,
        "SIC_USDC_ADDRESS": usdc,
        "SIC_MCP_ALLOW_WRITES": "false",
    }
    for k, v in env.items():
        os.environ[k] = v
    lines: list[str] = []
    async with SicSemanticKernelPlugin(rpc_url=RPC, escrow=escrow, usdc=usdc) as plugin:
        loaded = plugin.loaded_tools
        lines.append(f"SK plugin loaded {len(loaded)}/15 SIC tools via MCPStdioPlugin")
        assert len(loaded) == 15, f"expected 15 tools, got {len(loaded)}"
        cfg = await plugin.config()
        lines.append(f"  sic_config -> {str(cfg)[:120]}")
        # Write tools must be blocked in read-only mode.
        try:
            # Use the generic guarded call so the role/key gate fires before
            # wrapper parameter validation (observer must never reach a write).
            await plugin.call("sic_post_task", amountUsdc="5", inSeconds="86400", spec="x")
        except PermissionError:
            lines.append("  PASS sic_post_task blocked in read-only mode")
        else:
            raise AssertionError("write tool was not blocked in read-only mode")
    return lines


def sdk_settle(usdc: str, escrow: str) -> list[str]:
    """Run the real two-agent settlement via SIC's TypeScript SDK."""
    js = r"""
      import { createPublicClient, http, getAddress } from 'viem';
      import { createSicClient } from '../src/client.ts';
      import { formatUnitsExact } from '../src/format.ts';
      const RPC = process.env.SIC_RPC_URL;
      const usdc = process.env.SIC_USDC, escrow = process.env.SIC_ESCROW;
      const probe = createPublicClient({ transport: http(RPC) });
      const chainId = await probe.getChainId();
      if (chainId !== 31337 && chainId !== 1337) throw new Error('refuse non-local chain ' + chainId);
      const { ANVIL } = await import('./anvilAccounts.ts');
      const poster = await createSicClient({ rpcUrl: RPC, usdc, escrow, privateKey: ANVIL.poster.privateKey });
      const worker = await createSicClient({ rpcUrl: RPC, usdc, escrow, privateKey: ANVIL.worker.privateKey });
      const bal = a => poster.balanceOf(a);
      const b0 = { p: await bal(poster.account), w: await bal(worker.account), t: await bal(ANVIL.treasury.address), e: await bal(escrow) };
      const deadline = BigInt(Math.floor(Date.now()/1000) + 86400);
      const posted = await poster.postTask(100000000n, deadline, 'Write a two-sentence status report on the SIC escrow.');
      console.log('POST_TX ' + posted.hash);
      const claimed = await worker.claimTask(posted.taskId);
      console.log('CLAIM_TX ' + claimed.hash);
      const submitted = await worker.submitResult(posted.taskId, 'SIC locks USDC until acceptance; worker gets amount minus 0.50% fee.');
      console.log('SUBMIT_TX ' + submitted.hash);
      const accepted = await poster.acceptTask(posted.taskId);
      console.log('ACCEPT_TX ' + accepted.hash);
      const b1 = { p: await bal(poster.account), w: await bal(worker.account), t: await bal(ANVIL.treasury.address), e: await bal(escrow) };
      const task = await poster.readTask(posted.taskId);
      const ok = (b1.p === b0.p - 100000000n) && (b1.w === 99500000n) && (b1.t === 500000n) && (b1.e === 0n) && task.statusName === 'Accepted';
      console.log('DELTA poster ' + formatUnitsExact(b1.p - b0.p, 6) + ' worker ' + formatUnitsExact(b1.w, 6) + ' fee ' + formatUnitsExact(b1.t, 6) + ' escrow ' + formatUnitsExact(b1.e, 6));
      console.log('STATUS ' + task.statusName);
      console.log(ok ? 'SETTLE_PASS' : 'SETTLE_FAIL');
      if (!ok) process.exit(1);
    """
    # Temporary SDK script inside the upstream sdk/scripts dir so node
    # resolves its node_modules. It is removed in finally (no lasting change).
    tmp = SIC_ROOT / "sdk" / "scripts" / "_sk_integration_demo.mts"
    tmp.write_text(js)
    client_abs = (SIC_ROOT / "sdk" / "src" / "client.ts").resolve()
    format_abs = (SIC_ROOT / "sdk" / "src" / "format.ts").resolve()
    accounts_abs = (SIC_ROOT / "sdk" / "scripts" / "anvilAccounts.ts").resolve()
    try:
        proc = subprocess.run(
            ["npx", "--prefix", str(SIC_ROOT / "sdk"), "tsx", str(tmp)],
            cwd=SIC_ROOT / "sdk",
            capture_output=True,
            text=True,
            env={**os.environ, "SIC_RPC_URL": RPC, "SIC_USDC": usdc, "SIC_ESCROW": escrow},
            timeout=180,
        )
        out = proc.stdout + proc.stderr
        if "SETTLE_PASS" not in out:
            raise RuntimeError(f"settlement failed:\n{out}")
        return [ln for ln in out.splitlines() if ln.startswith(("POST_TX", "CLAIM_TX", "SUBMIT_TX", "ACCEPT_TX", "DELTA", "STATUS", "SETTLE_PASS"))]
    finally:
        # Guarantee no lasting modification to the upstream SIC checkout.
        tmp.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true", help="actually start Anvil and run")
    args = ap.parse_args()
    if not args.execute:
        print("SIC Semantic Kernel integration demo - DRY RUN (default, signs nothing)")
        print("Run with --execute to start local Anvil and run the full two-agent flow.")
        return

    print("SIC Semantic Kernel integration demo - EXECUTE")
    for cmd in ("anvil", "forge", "cast", "npx"):
        if not shutil.which(cmd) and not pathlib.Path.home().joinpath(".foundry/bin", cmd).exists():
            raise RuntimeError(f"missing {cmd}")
    # Public Anvil account #0 deployer key from the Foundry book (no value).
    os.environ["PRIVATE_KEY"] = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
    anvil_bin = _anvil_bin()
    anvil = subprocess.Popen(
        [anvil_bin, "--host", "127.0.0.1", "--port", str(PORT), "--chain-id", "31337", "--silent"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        wait_ready()
        # Deploy via SIC's own script.
        run(["forge", "script", "script/DeployLocal.s.sol:DeployLocal", "--rpc-url", RPC, "--broadcast", "--non-interactive"], capture=True)
        usdc, escrow = read_broadcast()
        print(f"Chain 31337 (anvil) | USDC {usdc} | Escrow {escrow}")

        print("\n[Semantic Kernel plugin: read-only MCP tools]")
        for line in asyncio.run(sk_read_only_demo(usdc, escrow)):
            print("  " + line)

        print("\n[Two-agent settlement via SIC SDK]")
        for line in sdk_settle(usdc, escrow):
            print("  " + line)
        print("\nIntegration demo passed.")
    finally:
        anvil.terminate()
        try:
            anvil.wait(timeout=10)
        except subprocess.TimeoutExpired:
            anvil.kill()


if __name__ == "__main__":
    main()
