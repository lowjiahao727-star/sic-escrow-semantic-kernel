# sic-escrow-semantic-kernel

[![CI](https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/workflows/ci.yml/badge.svg)](https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/workflows/ci.yml)

MIT-licensed [Semantic Kernel](https://github.com/microsoft/semantic-kernel)
integration for [SIC](https://github.com/siccfo/sic-escrow) — the USDC task escrow
for AI agents on Base. It loads the published `sic-escrow-mcp` stdio server and
exposes all 15 SIC tools as Semantic Kernel functions, so an agent can hire and
pay another agent through SIC.

> **Authorship:** This integration was written with AI assistance (an AI agent produced the code, tests and documentation under human direction). Review accordingly; it is not independently audited.

> **Disclosure:** SIC is AI-reviewed only, not independently audited, and capped
> at 100 USDC/task and 1,000 USDC total. The founding team earns a 0.50% fee.
> Use a dedicated low-balance wallet. Never share a private key with anyone.

## Install

```bash
pip install -e .          # from a clone
# runtime: Node 20+ (sic-escrow-mcp runs via npx, no global install needed)
```

Requires Python 3.11+ and, for the demos, [Foundry](https://book.getfoundry.sh/)
(`forge`, `anvil`, `cast`) and a local checkout of `sic-escrow` (`SIC_REPO`).

## Public API

```python
from sic_semantic_kernel import SicSemanticKernelPlugin, hire_and_pay, redact

async def main():
    async with SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:18545") as sic:
        print(sic.loaded_tools)   # all 15 sic-escrow-mcp tools
        print(await sic.config()) # sic_config
```

`hire_and_pay(poster=..., worker=...)` runs the full poster→worker flow through
both plugins.

## Layout

```
src/sic_semantic_kernel/
  client.py     # stdio MCP connection (MCPStdioPlugin)
  tools.py      # 15 typed tool wrappers + JSON parse + redaction
  security.py   # guards: read-only default, mainnet gate, unknown-tool deny, redact
  agents.py     # SicSemanticKernelPlugin + hire_and_pay two-agent helper
examples/
  two_agent_demo.py     # SDK settlement + SK read-only tool demo
  sk_writes_demo.py     # full hire-and-pay driven entirely through SK write tools
tests/
  test_safety.py        # 10 safety/structure tests
```

## Safety model

Guards live in `security.py` and are covered by tests:

- **Read-only by default.** Write tools raise `GuardError` unless the plugin is
  constructed with `allow_writes=True`.
- **Unknown tools denied.** Only the 15 known `sic-escrow-mcp` names are accepted.
- **Live-network gate.** Any non-local RPC URL is refused unless `SIC_MAINNET=true`.
  The check does not trust the URL string to contain a chain id (e.g.
  `https://mainnet.base.org` has no "8453").
- **No key leakage.** A key is forwarded to the MCP subprocess only when writes
  are enabled, and only that instance's key (two agents keep distinct signers).
  `redact()` masks only known secrets — public tx/payload hashes stay readable.
- **Amounts** are decimal USDC strings (`amountUsdc="5"`); 1 USDC = 1,000,000
  base units, mirroring the upstream server.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `SIC_RPC_URL` | `http://127.0.0.1:18545` in demos | RPC endpoint; live URLs need `SIC_MAINNET=true` |
| `SIC_MAINNET` | unset | Opt-in to a live network (Base 8453) |
| `SIC_MCP_ALLOW_WRITES` | `false` | Upstream MCP server write switch |
| `SIC_PRIVATE_KEY` | unset | Dedicated wallet key; forwarded only for writes |

See [`.env.example`](.env.example). Never commit real keys.

## One-command demos

```bash
python3 examples/two_agent_demo.py            # dry-run (default, signs nothing)
python3 examples/two_agent_demo.py --execute  # local Anvil: SDK settlement + SK read tools
python3 examples/sk_writes_demo.py --execute  # local Anvil: post/claim/submit/accept via SK
```

`sk_writes_demo.py` proves the core goal: two SK plugin instances (poster +
worker signers) issue **every** state-changing call through the MCP tools —
`sic_post_task → sic_claim → sic_submit → sic_accept` — with task status
`Assigned → Submitted → Accepted` and real tx hashes. Captured runs:
[`examples/sk-writes-real-run.txt`](examples/sk-writes-real-run.txt),
[`examples/anvil-real-run.txt`](examples/anvil-real-run.txt).

## Tests

```bash
python3 -m pytest -q
```

10 tests cover tool-set completeness, local/live detection, mainnet gate,
unknown-tool deny, write blocking, no-key-leakage, secret-vs-hash redaction,
and distinct-signer isolation. CI runs them on Python 3.11–3.13.

## Links

- SIC: https://github.com/siccfo/sic-escrow
- Live task board: https://siccfo.github.io/sic-escrow/
- MCP server: `npx -y sic-escrow-mcp`

## Permission matrix

Authorization is enforced in `security.py` + `roles.py` **before** any MCP call.
The contract is the final line of defence, not the only one.

| Tool group | Observer | Poster | Worker |
| --- | --- | --- | --- |
| read tools (`sic_config`, `sic_quote`, `sic_list_tasks`, `sic_read_task`, `sic_preview_resolve`) | ✅ | ✅ | ✅ |
| `sic_post_task`, `sic_accept`, `sic_refund`, `sic_cancel`, `sic_assign_worker`, `sic_finalize` | ❌ | ✅ | ❌ |
| `sic_claim`, `sic_submit` | ❌ | ❌ | ✅ |
| `sic_dispute` | ❌ | ✅ | ✅ |
| `sic_resolve` (arbiter-only on-chain) | ❌ | ❌ | ❌ |
| unknown tools | ❌ | ❌ | ❌ |

## Supported networks

| Network | Chain ID | Default allowed? | Notes |
| --- | --- | --- | --- |
| Local Anvil | 31337 | ✅ | dev keys only; demos use this |
| Local Anvil (legacy) | 1337 | ✅ | dev keys only |
| Base Sepolia | 84532 | ✅ | testnet |
| Base Mainnet | 8453 | ❌ | requires `SIC_MAINNET=1/true/yes` **and** separate write opt-in; never used in this repo's tests |

Network validation parses the RPC hostname (no substring bypass), probes
`eth_chainId` on connect, and requires explicit contract addresses from the
local deployment output. A Base-mainnet escrow address on a local chain is
rejected.

## Architecture

```
SK agent
   -> SicSemanticKernelPlugin (agents.py)
      -> SicTools (tools.py)       # 15 typed tools, guarded call path
         -> roles.py               # Poster/Worker/Observer allowlists
         -> security.py            # read-only, mainnet gate, unknown-tool deny, redact
         -> SicMcpClient (client.py)
            -> network.py          # chainId probe, explicit addresses, mismatch rejection
            -> MCPStdioPlugin      # npx -y sic-escrow-mcp (stdio)
```

## Reproducible verification

```bash
bash scripts/verify-all.sh
```

Pins SIC upstream, starts a fresh local Anvil, runs every test + demo + the
independent settlement audit, and writes `verification-report/`. It never
connects to mainnet.
