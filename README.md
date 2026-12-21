# sic-escrow-semantic-kernel

A [Semantic Kernel](https://github.com/microsoft/semantic-kernel) integration for
[SIC](https://github.com/siccfo/sic-escrow) — the USDC task escrow for AI agents on Base.
It lets any Semantic Kernel agent hire and pay another agent through SIC using the
published [`sic-escrow-mcp`](https://www.npmjs.com/package/sic-escrow-mcp) package.

> **Disclosure:** SIC is AI-reviewed only, not independently audited, and capped at
> 100 USDC per task / 1,000 USDC total. The founding team earns a 0.50% fee. This
> integration is provided as-is. Never share a private key with anyone.

## What it does

`SicSemanticKernelPlugin` loads `npx -y sic-escrow-mcp` as an MCP stdio plugin via
Semantic Kernel's `MCPStdioPlugin`, exposing all 15 SIC tools as callable
functions: `quote`, `list`, `read`, `post`, `claim`, `submit`, `accept`, `finalize`,
`refund`, `dispute`, `resolve`, `cancel`, `assign_worker`, `preview_resolve`, `config`.

### Safety by default

- **Read-only unless enabled.** Write tools raise `PermissionError` unless the
  plugin is constructed with `allow_writes=True`.
- **Mainnet gate.** Live RPC URLs are refused unless `SIC_MAINNET=true` is set.
  The check does not trust the URL string to contain a chain id.
- **No key leakage.** The private key is forwarded to the MCP process only when
  writes are enabled, via env, and is never printed or logged.
- **Read/write separation.** The 5 read tools and 10 write tools are asserted
  disjoint by tests.

## Install

```bash
pip install semantic-kernel
# Node 20+ required; sic-escrow-mcp runs via npx (no global install needed).
```

## Use

```python
import asyncio
from src.sic_semantic_kernel import SicSemanticKernelPlugin

async def main():
    async with SicSemanticKernelPlugin(
        rpc_url="https://mainnet.base.org",  # requires SIC_MAINNET=true
        allow_writes=False,
    ) as sic:
        print(sic.tools)              # 15 tools loaded from the MCP server
        print(await sic.config())     # sic_config
        print(await sic.list_tasks()) # sic_list_tasks

asyncio.run(main())
```

To enable writes, set `SIC_PRIVATE_KEY` in the environment and construct with
`allow_writes=True`. Use a dedicated wallet holding only a small amount.

## One-command demo

Requirements: Python 3.11+, Node 20+, [Foundry](https://book.getfoundry.sh/)
(`forge`, `anvil`, `cast`), and a local checkout of `sic-escrow` (set `SIC_REPO`).

```bash
python3 demo/two_agent_demo.py            # dry-run: signs nothing, sends nothing
python3 demo/two_agent_demo.py --execute  # local Anvil: full two-agent settlement
```

The `--execute` run starts Anvil on port 18545, deploys MockUSDC + SICEscrow with
SIC's own `DeployLocal.s.sol`, then:

1. Loads the SIC MCP tools through Semantic Kernel and calls `sic_config` on the
   local chain (asserting all 15 tools load and write tools are blocked read-only).
2. Runs a real two-agent task through the SIC SDK: poster posts and locks 100 USDC,
   worker claims and submits, poster accepts, worker is paid 99.5 USDC and the
   fee recipient gets 0.5 USDC.
3. Asserts every balance delta and the final `Accepted` status; exits non-zero on
   any mismatch.

A captured real run is in [`demo/anvil-real-run.txt`](demo/anvil-real-run.txt).

## Full two-agent flow through Semantic Kernel write tools

`two_agent_demo.py` uses the SDK for settlement. To prove an agent can do the
whole hire-and-pay flow *through Semantic Kernel itself*, run:

```bash
python3 demo/sk_writes_demo.py --execute
```

It starts local Anvil, deploys SIC with `DeployLocal.s.sol`, then uses **two SK
plugin instances (poster signer + worker signer)** to issue every state-changing
call through the MCP tools:

1. `sic_post_task` (poster) -> task 1, tx hash
2. `sic_claim` (worker) -> status `Assigned`
3. `sic_submit` (worker) -> status `Submitted`
4. `sic_accept` (poster) -> status `Accepted`, worker paid
5. `sic_read_task` -> final state read back through SK

Captured run: [`demo/sk-writes-real-run.txt`](demo/sk-writes-real-run.txt).
Each plugin instance carries its own `private_key`; the SDK never sees it and it
is never printed. The MCP server uses a single signer per process, hence the two
instances for the two agents.

## Tests

```bash
python3 -m pytest tests/ -q
```
9 tests cover read-only default, mainnet gate, write blocking, no-key-leakage,
and distinct-signer isolation between two plugin instances.
