# sic-escrow-semantic-kernel

**SIC production guardrails** for [SIC](https://github.com/siccfo/sic-escrow) (USDC task escrow for AI agents on Base) via `npx -y sic-escrow-mcp@0.1.0`:

- **framework-agnostic `sic_guardrails`** — `guard_tool_call(role, tool, args)` + `verify_settlement(receipts)`
- **LangChain / CrewAI** — 15 tools each through `guard_tool_call`, with read-only/mainnet/spend-cap negative tests (`adapters/langchain/`, `adapters/crewai/`)
- **Claude Desktop / Cursor / OpenClaw** — dual-server `.mcp.json` + guarded `npx -y sic-guardrails-mcp` config (`adapters/openclaw/.mcp.json`) + one-command Anvil demo (`adapters/claude-cursor/demo.sh`)
- **ElizaOS** — 15 Actions through `guard_tool_call`, with negative tests
- **Semantic Kernel** — 15 SK functions + deterministic and optional real-LLM paths
- **MCP-native npm delivery** — `npx -y sic-guardrails-mcp@0.2.4` is the single guarded entry point; one policy path is reusable across MCP hosts instead of reimplemented per framework (`npm/sic-guardrails-mcp/examples/compatibility.md`)

Install: `pip install sic-escrow-semantic-kernel==0.2.2` (Python) or the one-command MCP launcher `npx -y sic-guardrails-mcp@0.2.4` (npm: https://www.npmjs.com/package/sic-guardrails-mcp; it bootstraps the pinned Python backend automatically). The same MCP-native process is reusable from Claude/Cursor/OpenClaw and the thin ElizaOS/LangChain/CrewAI adapters. PyPI: https://pypi.org/project/sic-escrow-semantic-kernel/0.2.2/ , https://pypi.org/project/sic-guardrails/0.2.2/

### P0/P1 hardening (2026-12-28)

- **Mandatory pre-settlement verification** (`pre_settlement.verify_before_settlement`): re-reads chain ID and `getTask(uint256)` from the live RPC before `sic_accept`/`sic_finalize`/`sic_refund`/`sic_cancel`/`sic_resolve`, verifies poster/worker, amount, deadline, status, `specHash`/`resultHash`, duplicate settlement, and re-checks state before broadcast to narrow TOCTOU. Errors block broadcast and never commit budget.
- **Task-bound Evidence Manifest (`sic-evidence-manifest/v1`)** (`task_evidence.py`): binds chain, escrow, task ID, spec/result hash, poster, worker, file paths, SHA-256, size, type and count; detects tampering, deletion, traversal and symlinks. Set `SIC_TASK_EVIDENCE_MANIFEST` to enforce it before settlement; independent verifier: `python3 -m sic_semantic_kernel.task_evidence <manifest> [key=value ...]`.
- **Hash-chained audit log** (`hash_audit.py`): prev_hash + entry hash chain with secret redaction; independent verifier/report: `python3 -m sic_semantic_kernel.hash_audit <log> [--export <dest>]`.
- **Test status**: 485 passed, ruff/mypy clean; local Anvil Post→Claim→Submit→Accept executed with real tx hashes. Ethereum Sepolia testnet round trip executed (zero real value; see `docs/sepolia-testnet-verification-2026-12-28.md`). **Base mainnet real-funds round trip NOT executed.**
- 26-module audit: [`docs/hardening-audit-2026-12-28.md`](docs/hardening-audit-2026-12-28.md).

## Install

```bash
pip install -e ".[dev]"     # from a clone (Python 3.11-3.13)
# runtime: Node 20+ for `npx -y sic-escrow-mcp@0.1.0`
# local demo only: Foundry 1.11.x (forge / anvil / cast)
```

## Adapters

- `adapters/claude-cursor/.mcp.json` — two `sic-escrow-mcp` servers (poster / worker, distinct signers), fail-closed `SIC_MCP_ALLOW_WRITES=false` / `SIC_MAINNET=true`; `adapters/claude-cursor/demo.sh` runs a real dual-MCP-stdio lifecycle (evidence: `verification-report/claude-cursor-stdio.json`).
- `adapters/elizaos/plugin-sic-escrow-guardrails.py` — 15 Actions calling `guard_tool_call` before forwarding to `npx -y sic-escrow-mcp@0.1.0`.
- `src/sic_semantic_kernel/` — Semantic Kernel plugin built on the same guardrails.

## Quick start (one command)

Prerequisites: Python 3.11-3.13, Node 20+, and Foundry 1.11.x (`forge` / `anvil` / `cast`).

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
pip install -e ".[dev]"
./verify.sh
```

`verify.sh` is the canonical clean-clone acceptance path. It automatically
clones and pins the upstream SIC repository, installs its pinned Foundry
libraries, starts loopback Anvil, deploys the unmodified `MockUSDC` and
`SICEscrow` through `script/DeployLocal.s.sol`, runs separate poster/worker MCP
sessions through the Semantic Kernel tools, asserts exact balances, executes
negative safety tests, and verifies the evidence manifest. No model API key or
Base mainnet transaction is required.

The detailed criterion-to-artifact mapping is in
[`docs/acceptance-evidence.md`](docs/acceptance-evidence.md).

Maintainer review packet: [docs/maintainer-review-packet.md](docs/maintainer-review-packet.md)

For a shorter lifecycle-only smoke test after dependencies are ready, run
`./scripts/quickstart.sh` ([script](scripts/quickstart.sh)).

Release: [v0.2.2](https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/releases/tag/v0.2.2)

## 30-second integration (10 lines)

```python
import asyncio
from sic_semantic_kernel import SicSemanticKernelPlugin

async def main():
    async with SicSemanticKernelPlugin(
        rpc_url="http://127.0.0.1:8545", escrow="0xEscrow", usdc="0xUSDC",
        role="poster", allow_writes=True, private_key="0xKey",
    ) as plugin:
        kernel = plugin.register_with_kernel()
        print(await kernel.invoke(kernel.plugins["SIC"]["sic_quote"], amountUsdc="1"))

asyncio.run(main())
```

## Safety defaults

- read-only unless `allow_writes=True`; unknown tools denied; keys never printed
- Base mainnet refused unless `SIC_MAINNET=true` (writes also need `SIC_MCP_ALLOW_WRITES=true`)
- per-role signer keys; a key is never forwarded to the MCP for observer calls
- persistent budget ledger (per-tx / cumulative / daily / uncertain exposure),
  HMAC-protected (>=32-byte key required in production mode)
- one-time approval tokens bound to tool + params + expiry + chain/escrow/signer

## Links

- SIC: https://github.com/siccfo/sic-escrow
- Live task board: https://siccfo.github.io/sic-escrow/
- MCP server: `npx -y sic-escrow-mcp@0.1.0`
- Bounty P1 (issue #111): https://github.com/siccfo/sic-escrow/issues/111
- Integration PR #126: https://github.com/siccfo/sic-escrow/pull/126

## Local full verification (local Anvil, deterministic)

```bash
./scripts/showcase.sh        # 11 stages: SK agent + edge + real MCP + attacks + recovery + scorecard
./scripts/verify-all.sh      # tests + every demo + independent settlement audit
```

`showcase.sh` clones/pins SIC, starts Anvil, deploys mock USDC and runs the
real SK MCP tools end to end:

- **two agents**: poster posts, worker claims, submits, poster accepts and the
  worker is paid **1 USDC** (−1 / +0.995 / +0.005 fee / escrow 0)
- **agent-driven** `examples/sk_agent_demo.py`: SK Kernel + filter + audit
  events, `kernel.invoke` per step (`SK_AGENT: PASS`)
- **edge cases** `examples/sk_edge_demo.py`: resolve 0/50/100%, cancel, refund
  after deadline, finalize, and rejected self-claim/early-accept
- **security attacks**, transaction fault recovery, and the evidence manifest

Deterministic mode: no model API key is used; the demo script drives the step
order and each step goes through the guarded SK MCP write tools. No mainnet.

> **Authorship:** This integration was written with AI assistance (an AI agent produced the code, tests and documentation under human direction). Review accordingly; it is not independently audited.

> **Disclosure:** SIC is AI-reviewed only, not independently audited, and capped
> at 100 USDC/task and 1,000 USDC total. The founding team earns a 0.50% fee.
> Use a dedicated low-balance wallet. Never share a private key with anyone.

## Why this integration

Semantic Kernel agents can call any MCP server, but a raw tool call has no
money guardrails: an agent (or a prompt-injected one) can post a task, spend
the budget, or replay a stale approval. This repo wraps the published
`sic-escrow-mcp` server so every SIC call goes through one guarded path:
role/permission checks, a persistent budget ledger (per-tx, cumulative, daily,
uncertain exposure), one-time approval tokens bound to tool+params+expiry+
chain/escrow/signer, and post-settlement receipt/event verification.

## What you get

- **All 15 SIC tools** as Semantic Kernel functions (`sic_post_task` … `sic_cancel`), loaded from the published `npx -y sic-escrow-mcp@0.1.0` stdio server.
- **Two agents, one escrow**: a poster agent posts/accepts and a worker agent claims/submits through `kernel.invoke`, each with its own signer and role.
- **Money safety beyond the wrapper**: a persistent budget ledger (per-tx, cumulative, daily, uncertain exposure), one-time approval tokens bound to tool + parameters + expiry + chain/escrow/signer, and a role/permission matrix enforced before every MCP call.
- **Read-only by default**: writes need `allow_writes=True`; Base mainnet needs `SIC_MAINNET=true` (writes also need `SIC_MCP_ALLOW_WRITES=true`); unknown tools are denied; keys are never printed.
- **Verifiable evidence**: one command runs a real local-Anvil lifecycle (no mainnet), writes `verification-report/`, and an independent verifier checks the SHA256 evidence manifest.

## What makes this implementation different

| Capability | Where |
|---|---|
| Persistent budget ledger (per-tx / cumulative / daily / uncertain) | `src/sic_semantic_kernel/persistent_budget.py`, `tests/test_f8_f9_f10_audit.py` |
| One-time approval tokens + chain/escrow/signer scope | `src/sic_semantic_kernel/approval.py`, `src/sic_semantic_kernel/client.py` |
| Role/permission matrix before every MCP call | `src/sic_semantic_kernel/roles.py`, `tests/test_roles.py` |
| On-chain receipt + event attribution verification | `src/sic_semantic_kernel/tools.py` (`_verify_settlement_after_result`) |
| Two-agent SK lifecycle with real local Anvil txs | `examples/sk_agent_demo.py`, `examples/sk_edge_demo.py` |
| Evidence manifest + independent verifier + scorecard | `scripts/verify_evidence_manifest.py`, `src/sic_semantic_kernel/scorecard.py` |
| Cross-platform CI (Ubuntu/macOS/Windows x 3.11-3.13) + e2e + strict scorecard | `.github/workflows/ci.yml` |

## How to confirm the demo is real (not hardcoded)

```bash
./scripts/showcase.sh                 # real Anvil + real MCP + real receipts
python3 scripts/verify_evidence_manifest.py   # independent SHA256 manifest check
python3 -m sic_semantic_kernel.scorecard      # 10-criteria scorecard
```

The showcase prints the transaction hashes it sends; `verification-report/transaction-receipts.json` and `verification-report/ultimate/real-mcp-e2e.json` record the receipts and balances, and the manifest hashes bind the evidence files. Unit/security tests never need a chain; the e2e/scorecard stages do.

## Judge quick-start (one command, local Anvil only)

```bash
pip install -e ".[dev]" && ./scripts/showcase.sh
```

`showcase.sh` auto-clones and pins `siccfo/sic-escrow` to `834b12de`, starts
Anvil, and runs the full SK-native lifecycle. Recorded `sk_agent_demo.py`
output (4 real `kernel.invoke` calls, public dev keys, no mainnet):

```
[SK] sic_post_task tx=0x4bcd80f8da287fc08a30bdd29629265598a8c12b8022a43e82aa2e78a6f2ae8a kernel_invoked=True audit=2
[SK] sic_claim     tx=0x7930100668241927e5de21f77039d808c8392e09f0dd03f52048cd1e8c9c68e3 kernel_invoked=True audit=2
[SK] sic_submit    tx=0x01fe9f3ee8c044effa019f00c22173460e76112ed9b2f87e2d139a0112d3bc16 kernel_invoked=True audit=2
[SK] sic_accept    tx=0xe4f41f44b17215120f4605b3fecacf4819db9f02b87cdeaa37873a963c042a0f kernel_invoked=True audit=2
SK_AGENT: PASS
worker +0.995000 USDC | treasury +0.005000 | escrow 0 (integer base units)
```

`sk_edge_demo.py` verifies 11 edge cases via real `kernel.invoke` calls
(resolve 0/50/100%, cancel, refund after deadline, finalize, and rejected
self-claim / early-accept / cancel-Assigned / refund-early / finalize-early),
with exact USDC balance deltas and status assertions (`SK_EDGE: PASS`).
Security showcase is 15/15 (unit/fake-MCP checks, NOT on-chain attacks).
See `REPRODUCE.md` for exact commands and current CI status.

## Security limitations (read this before using real funds)

- **Local rollback**: deleting or consistently rolling back both the journal
  and its `.head` file resets state; a local file store cannot detect this.
  An external monotonic anchor (`AnchorStore`) is the supported path for
  rollback resistance but no persistent implementation ships.
- **HMAC**: the budget ledger requires a key (>=32 bytes) in production mode;
  SHA-only mode is an explicit test-only opt-in.
- **Upstream atomicity**: the MCP interface has no compare-and-settle; the
  client verifies settlement after the fact and keeps the budget UNCERTAIN
  until on-chain evidence matches. This does not eliminate the TOCTOU window.
- **No third-party audit; no mainnet funds path has been exercised.**
- Full threat model: `SECURITY.md`; audit reports: `verification-report/ultimate-audit/`.

## Install

```bash
pip install -e .          # from a clone
# runtime: Node 20+ (sic-escrow-mcp runs via npx, no global install needed)
```

Requires Python 3.11+ and, for the demos, [Foundry](https://book.getfoundry.sh/)
(`forge`, `anvil`, `cast`). `showcase.sh` auto-clones and pins `sic-escrow`; `SIC_REPO` is optional.

## Public API

`SicSemanticKernelPlugin` requires an RPC URL **and explicit contract addresses**.
There is no silent mainnet default. On a local Anvil, read the deployed addresses
from SIC's official `DeployLocal.s.sol` broadcast output:

```python
import asyncio, json
from pathlib import Path
from sic_semantic_kernel import SicSemanticKernelPlugin, hire_and_pay, redact

RPC = "http://127.0.0.1:18545"
# From: forge script script/DeployLocal.s.sol:DeployLocal --rpc-url $RPC --broadcast
BROADCAST = Path("sic-escrow/broadcast/DeployLocal.s.sol/31337/run-latest.json")

def deployed_addresses(broadcast: Path) -> tuple[str, str]:
    txns = json.loads(broadcast.read_text())["transactions"]
    creates = [t for t in txns if t.get("transactionType") == "CREATE"]
    usdc = next(t["contractAddress"] for t in creates if t["contractName"] == "MockUSDC")
    escrow = next(t["contractAddress"] for t in creates if t["contractName"] == "SICEscrow")
    return escrow, usdc

async def main():
    escrow, usdc = deployed_addresses(BROADCAST)
    # Observer: read-only. No private key is passed or forwarded to the subprocess.
    async with SicSemanticKernelPlugin(rpc_url=RPC, escrow=escrow, usdc=usdc) as sic:
        print(sic.loaded_tools)          # the 15 sic-escrow-mcp tools
        print(await sic.config())        # sic_config (read-only)
        print(await sic.list_tasks())    # sic_list_tasks (read-only)

    # WRITE EXAMPLE (not executed here): a poster with an explicit role and a
    # dedicated low-balance key. Writes require BOTH role permission and
    # allow_writes=True. Never use a real/mainnet key.
    # poster = SicSemanticKernelPlugin(
    #     rpc_url=RPC, escrow=escrow, usdc=usdc,
    #     role="poster", allow_writes=True,
    #     private_key="0xYOUR_DEDICATED_ANVIL_DEV_KEY",  # placeholder only
    # )
    # async with poster:
    #     await poster.post_task(amountUsdc="5", inSeconds="86400", spec="...")

asyncio.run(main())
```

`hire_and_pay(poster=..., worker=...)` runs the full poster→worker flow through
both plugins. See `examples/sk_writes_demo.py` for a runnable local-Anvil version.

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
  test_safety.py        # 10 safety/structure tests (470 tests total in tests/)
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
| `SIC_ESCROW_ADDRESS` | demo deploy output | escrow contract address (explicit, no default) |
| `SIC_USDC_ADDRESS` | demo deploy output | USDC token address (explicit, no default) |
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
- Bounty P1 (issue #111): https://github.com/siccfo/sic-escrow/issues/111
- Integration PR #126: https://github.com/siccfo/sic-escrow/pull/126
- MCP server: `npx -y sic-escrow-mcp`

## Permission matrix

Authorization is enforced in `security.py` + `roles.py` **before** any MCP call.
The contract is the final line of defence, not the only one. This table is
machine-checked against the code by `tests/test_role_matrix_consistency.py`.

| Tool | Access | Observer | Poster | Worker | Arbiter | Private key | allow_writes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| sic_config | read | ✅ | ✅ | ✅ | ✅ | no | no |
| sic_quote | read | ✅ | ✅ | ✅ | ✅ | no | no |
| sic_list_tasks | read | ✅ | ✅ | ✅ | ✅ | no | no |
| sic_read_task | read | ✅ | ✅ | ✅ | ✅ | no | no |
| sic_preview_resolve | read | ✅ | ✅ | ✅ | ✅ | no | no |
| sic_post_task | write | ❌ | ✅ | ❌ | ❌ | yes | yes |
| sic_assign_worker | write | ❌ | ✅ | ❌ | ❌ | yes | yes |
| sic_claim | write | ❌ | ❌ | ✅ | ❌ | yes | yes |
| sic_submit | write | ❌ | ❌ | ✅ | ❌ | yes | yes |
| sic_accept | write | ❌ | ✅ | ❌ | ❌ | yes | yes |
| sic_finalize | write | ❌ | ✅ | ❌ | ❌ | yes | yes |
| sic_dispute | write | ❌ | ✅ | ✅ | ❌ | yes | yes |
| sic_resolve | write | ❌ | ❌ | ❌ | ✅ | yes | yes |
| sic_refund | write | ❌ | ✅ | ❌ | ❌ | yes | yes |
| sic_cancel | write | ❌ | ✅ | ❌ | ❌ | yes | yes |
| unknown tools | — | ❌ | ❌ | ❌ | ❌ | no | no |

Read tools need no key/allow_writes; every write tool needs its role, a bound
key, and `allow_writes=True`. `sic_resolve` is arbiter-only on-chain.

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

## Requirements

| Dependency | Version | Needed for |
| --- | --- | --- |
| Python | 3.11, 3.12 or 3.13 | library + all tests (`semantic-kernel==1.48.0` (pinned)) |
| Node.js | 20+ | `sic-escrow-mcp` runs via `npx` at runtime (no global install) |
| Foundry | 1.11.0 (`forge`, `anvil`, `cast`) | local Anvil demos and E2E only |
| SIC upstream | commit `834b12def092c0008672f57defca35391e0a1e04` | pinned local deploy flow (`SIC_REPO`) |

### Install steps

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
python3 -m pip install -e ".[dev]"       # library + pytest/ruff/mypy
# Node 20+ must be on PATH; `npx -y sic-escrow-mcp@0.1.0` is fetched at runtime.
# For demos only: curl -L https://foundry.paradigm.xyz | bash && foundryup
git clone https://github.com/siccfo/sic-escrow.git ../sic-escrow
```

## Quick Start (30 seconds)

```bash
./scripts/showcase.sh     # 470 tests + 15 security checks + two-agent + lifecycle + edge + scorecard
python3 examples/security_showcase.py   # 5 attack scenarios only (5/5 PASS)
```

Both commands are local-only: `SIC_MAINNET` is unset, no real funds, no mainnet tx.
Each run generates a text transcript at
`verification-report/showcase-summary.txt`; the CI workflow uploads generated
verification reports as run artifacts. A screen recording was NOT produced.

## MCP tool list (15, live-verified against sic-escrow-mcp@0.1.0)

| Tool | Access | Typed wrapper |
| --- | --- | --- |
| `sic_config` | read | `config()` |
| `sic_quote` | read | `quote(amount=..., amount_usdc=...)` |
| `sic_list_tasks` | read | `list_tasks()` |
| `sic_read_task` | read | `read_task(task_id)` |
| `sic_preview_resolve` | read | `preview_resolve(task_id, worker_bps)` |
| `sic_post_task` | write (poster) | `post_task(...)` |
| `sic_assign_worker` | write (poster) | `assign_worker(task_id, worker)` |
| `sic_claim` | write (worker) | `claim(task_id)` |
| `sic_submit` | write (worker) | `submit(task_id, result)` |
| `sic_accept` | write (poster) | `accept(task_id)` |
| `sic_finalize` | write (poster) | `finalize(task_id)` |
| `sic_dispute` | write (poster/worker) | `dispute(task_id, reason)` |
| `sic_resolve` | write (arbiter) | `resolve(task_id, worker_share_bps)` |
| `sic_refund` | write (poster) | `refund(task_id)` |
| `sic_cancel` | write (poster) | `cancel(task_id)` |

Note: `resolve` uses `workerShareBps` (integer) while `preview_resolve` uses
`workerBps` (string) — the wrappers enforce the correct wire type.

## Two-agent lifecycle

`examples/sk_writes_demo.py` drives the whole flow through Semantic Kernel MCP
tools using two plugin instances with distinct signers:

```
Poster agent: sic_post_task ──────────────────────┐
Worker agent:            sic_claim → sic_submit   │
Poster agent:                          sic_accept ┘
             → status: Assigned → Submitted → Accepted
             → worker +99.5 USDC, treasury +0.5 USDC, escrow 0
```

`examples/audit_demo.py` repeats the lifecycle while reading real on-chain
balances and receipts and reconciling them with the independent audit module.

## Verification report

After `bash scripts/verify-all.sh`, machine-readable evidence is in
`verification-report/`:

`test-results.json`, `security-results.json`, `schema-validation.json`,
`balance-reconciliation.json`, `settlement-audit.md`, `transaction-receipts.json`,
`demo-transcript.txt`, `scorecard.json`, `summary.md`.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `escrow and usdc addresses are required` | Pass explicit addresses from the local `DeployLocal.s.sol` broadcast; no silent mainnet default. |
| `Live network RPC refused unless SIC_MAINNET is set` | Expected safety gate; use local Anvil or set `SIC_MAINNET=true` intentionally. |
| `Role 'observer' cannot perform write` | Construct with `role="poster"`/`"worker"`/`"arbiter"` **and** `allow_writes=True` and a bound key. |
| `Write tool requires a bound signing key` | Pass a dedicated low-balance dev key; observer never receives keys. |
| `Refusing task of X USDC ... SIC_MCP_MAX_TASK_USDC` | Set `SIC_MCP_MAX_TASK_USDC` to the intended cap before connecting. |
| MCP schema mismatch error | Upstream `sic-escrow-mcp` changed; pin `0.1.0` and re-run `tests/test_mcp_schema.py`. |
| `anvil not found` | Install Foundry 1.11.0; demos resolve `anvil` via PATH with a home fallback. |

All demo failures exit non-zero. No mainnet transaction is ever sent by this repo.

### One-command judge reproduction (Semantic Kernel native)

```bash
python3 -m pip install -e ".[dev]"
./scripts/showcase.sh
```

This runs the full SK-native lifecycle: `sk_agent_demo.py` (4 real
`kernel.invoke` calls, poster→worker→accept, real USDC deltas),
`sk_edge_demo.py` (8 real `kernel.invoke` calls: dispute→resolve 60/40,
cancel, refund after deadline), real MCP stdio wire capture, concurrency 5/5,
fault recovery 6/6, 15 security checks and evidence-driven scorecard.
All state is local Anvil + mock USDC + public dev keys.

**CI status (current):** run `52093883933` on evidence source commit
`718678c96e4ad5102e9a843ffa9a87a98a6b6254` is **GREEN** — all configured
Python 3.11/3.12/3.13 matrix jobs, the real-Anvil `e2e` job, and the strict
`scorecard` job passed. The scorecard binds CI evidence to the commit and fails
on stale, missing, cancelled, or partial results. The macOS matrix uses
`macos-15-intel`; local runs are not CI evidence. See
[scripts/bind_ci_evidence.py](scripts/bind_ci_evidence.py) and
[scripts/verify_evidence_manifest.py](scripts/verify_evidence_manifest.py).

## Current test status

**470 tests pass** (`python3 -m pytest tests/ -q`), covering kernel
direct-invocation authorization, live MCP schema, version pinning, role
isolation, malicious-data cases, secret redaction, network gates,
recovery/idempotency, and scorecard evidence integrity. Ruff and Mypy are clean.
No mainnet transaction was ever sent. This integration is AI-assisted with
self-generated evidence, NOT a third-party security audit.

### Upgrading the MCP version

The runtime and the schema test share ONE constant:
`src/sic_semantic_kernel/version.py::PINNED_MCP_VERSION` (currently `0.1.0`).
To upgrade: bump that constant, run `python3 -m pytest tests/test_mcp_schema.py -q`
against the live pinned package, fix any schema drift, update this README, and
re-run `bash scripts/verify-all.sh`. The subprocess always launches
`npx -y sic-escrow-mcp@<PINNED_MCP_VERSION>` — no floating "latest" fallback,
and tool-schema drift fails closed.


## Transaction recovery (Round 3)

Receipt states are explicit: `CONFIRMED` (status 0x1), `FAILED` (status 0x0),
`NEEDS_RECONCILIATION` (no receipt / RPC timeout / error / malformed), and
`INVALID_HASH`. A missing receipt is **never** treated as failure, and uncertain
transactions are never blindly retried. Query any tx by hash via `recovery.status_by_hash()`.

## Scorecard evidence integrity

The scorecard runs the full suite, validates every evidence file via
`evidence.py` (commit binding + rewritten SHA256 + stale/empty detection), and
reports PASS / FAIL / NOT VERIFIED / NOT RUN. This is a **custom acceptance
scorecard, not an official SIC score or an independent security audit**.

## Guarded MCP proxy budget environment (0.2.2)

`npx -y sic-guardrails-mcp` uses a persistent JSONL budget ledger (survives proxy restarts):

- `SIC_MCP_MAX_TASK_USDC` (default `5`): per-transaction cap.
- `SIC_GUARDRAILS_MAX_TOTAL_USDC` (default `10`): cumulative cap across processes/restarts.
- `SIC_GUARDRAILS_JOURNAL`: ledger path (default `~/.sic_guardrails/budget.jsonl`).
- `SIC_GUARDRAILS_JOURNAL_KEY`: HMAC key (32+ bytes) for tamper-proof hash chaining; without it the ledger runs SHA-256-only mode with a warning on stderr.

The child MCP process receives a strict environment whitelist, and `SIC_PRIVATE_KEY` is forwarded only to write-capable roles (`poster`/`worker`/`arbiter`) with `--allow-writes`.
