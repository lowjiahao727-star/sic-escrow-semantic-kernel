"""F10 PoC: approval token is NOT bound to chain id / escrow / signer.

A token issued for one environment (local Anvil, escrow A, signer 1) is
accepted by a different environment (Base mainnet chain id, escrow B, signer 2)
whenever the same approval secret is configured.
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/root/workspace/moneyfinder/sic-escrow-semantic-kernel/src")

from sic_semantic_kernel.approval import ApprovalManager  # noqa: E402
from sic_semantic_kernel.client import (  # noqa: E402
    FrozenSecurityConfig, SicMcpClient, _derive_signer, approval_scope,
)
from sic_semantic_kernel.tools import call_tool  # noqa: E402

SECRET = "APPROVAL_SECRET_123"
KEY1 = "0x" + "ab" * 32
KEY2 = "0x" + "cd" * 32
ESCROW_A = "0x" + "1" * 40
ESCROW_B = "0x" + "2" * 40
USDC = "0x" + "3" * 40
TMP = Path(tempfile.mkdtemp(prefix="f10-"))


def make_client(name, *, chain_id, escrow, key, journal):
    c = SicMcpClient(
        rpc_url="http://127.0.0.1:9999", escrow=escrow, usdc=USDC, role="poster",
        allow_writes=True, private_key=key, approval_required=True,
        approval_token=SECRET, approval_journal=str(journal),
    )

    tx = "0x" + "ef" * 32
    resp = '{"dryRun": false, "taskId": "1", "status": "Accepted", "tx": "' + tx + '"}'

    async def dispatch(self, name_, **kw):
        return type("R", (), {"text": resp, "isError": False})()

    c._mcp = type("F", (), {"call_tool": dispatch})()
    # Mirror what connect() does: scoped ApprovalManager.
    signer = _derive_signer(key)
    from sic_semantic_kernel.approval import FileConsumptionStore
    mgr = ApprovalManager(SECRET, store=FileConsumptionStore(journal, key=SECRET),
                          scope=approval_scope(chain_id, escrow, signer))
    c.approval_manager = mgr
    c._frozen = FrozenSecurityConfig(
        role="poster", allow_writes=True, has_key=True, chain_id=chain_id,
        network="local-anvil" if chain_id == 31337 else "base-mainnet",
        approval_required=True, approval_token=SECRET,
        approval_manager=mgr, signer=signer,
        budget=None, rpc_url=c.rpc_url, escrow=escrow, usdc=USDC, secrets=(key,),
    )
    c._chain_prober = lambda _u: chain_id
    return c


async def main():
    # Environment 1: local Anvil chain 31337, escrow A, key 1.
    c1 = make_client("local", chain_id=31337, escrow=ESCROW_A, key=KEY1,
                     journal=TMP / "j1.jsonl")
    token = c1.approval_manager.issue("sic_accept", {"taskId": "1"})
    print("token issued for env1 (chain 31337, escrow A, signer key1):", token[:24] + "...")

    r1 = await call_tool(c1, "sic_accept", taskId="1", approval_token=token)
    print("env1 call_tool error:", r1.error)

    # Environment 2: Base mainnet chain 8453, different escrow, different signer.
    c2 = make_client("mainnet", chain_id=8453, escrow=ESCROW_B, key=KEY2,
                     journal=TMP / "j2.jsonl")
    r2 = await call_tool(c2, "sic_accept", taskId="1", approval_token=token)
    print("env2 call_tool error (same token, different chain/escrow/signer):", r2.error)
    print("TOKEN REUSED ACROSS ENVIRONMENTS" if r2.error is None else "blocked")

    # Also show the token does not depend on the environment at all.
    print("payload fields signed:", "exp, tool, digest(tool+params), nonce (no chain/escrow/signer)")


asyncio.run(main())
