# Brutal Competitive Quality Audit (independent, evidence-based)

Baseline: c32e0198e5d88d6ce44df1acc0a0884fc534dc05 (tag baseline-championship-c32e0198).
Method: direct shallow clones (/tmp/champ-*, /tmp/comp/*), GitHub Actions API,
local test/typecheck runs. No marketing claims taken at face value. No code copied.

## 0. CI truth (GitHub API, fetched live)
| Project | Latest run | Conclusion | Notes |
|---|---|---|---|
| ElizaOS #131 | 51077301807 | success | Node24/26; CI does NOT run real Anvil/MCP |
| PydanticAI #119 | none | N/A | 0 workflow runs |
| n8n #127 | 50754607175 | success | Node20/22 + anvil-e2e (3 jobs) |
| LangGraph #121 | 50785902855 | success | typecheck + demo (real Anvil) |
| LlamaIndex #120 | 50742500241 | success | Python 3.10-3.13 unit only |
| CrewAI #133 | 51009907605 | success | Python 3.11/3.12 unit only |
| **Ours (pushed 2ce1a0f7)** | **51077541325** | **failure** | e2e + 9 jobs success; macOS 3.13 CANCELLED steps=0 |

**This red top-level CI is our single largest objective disadvantage.**

## 1. Unified rubric (20 dimensions, 0-5 each, evidence-only)

| Dimension | ElizaOS | PydanticAI | n8n | LangGraph | LlamaIndex | CrewAI | Ours |
|---|---|---|---|---|---|---|---|
| Architecture/maintainability | 5 | 4 | 4 | 4 | 4 | 3 | 4 |
| Correctness/functional completeness | 4 | 4 | 4 | 4 | 4 | 3 | 4 |
| Security engineering | 5 | 4 | 4 | 2 | 3 | 2 | 5 |
| Authorization/policy enforcement | 5 | 4 | 4 | 1 | 3 | 2 | 5 |
| Transaction reliability | 4 | 3 | 3 | 3 | 3 | 2 | 5 |
| Concurrency | 4 | 3 | 3 | 2 | 2 | 2 | 5 |
| Persistence/crash recovery | 4 | 2 | 2 | 1 | 1 | 1 | 5 |
| Error handling | 4 | 4 | 4 | 3 | 3 | 3 | 4 |
| MCP integration quality | 5 | 4 | 5 | 4 | 3 | 3 | 5 |
| Framework-native integration | 5 | 5 | 5 | 5 | 5 | 2 | 4 |
| Testing depth | 5 | 3 | 4 | 0 | 4 | 3 | 5 |
| Real integration testing | 3 (manual) | 3 (manual) | 5 (CI) | 5 (CI) | 3 (manual) | 3 | 5 (CI) |
| CI reliability | 5 | 0 | 5 | 5 | 5 | 5 | 2 (cancelled) |
| Dependency management | 4 | 2 | 4 | 2 | 4 | 3 | 5 |
| Documentation quality | 5 | 4 | 4 | 4 | 4 | 2 | 4 |
| Installation experience | 3 | 5 | 3 | 4 | 4 | 3 | 4 |
| Developer experience | 4 | 4 | 4 | 4 | 4 | 3 | 4 |
| Production readiness | 3 | 3 | 4 | 2 | 3 | 2 | 4 |
| Reproducibility | 4 | 5 | 4 | 5 | 4 | 2 | 4 |
| Reviewer experience | 5 | 5 | 4 | 4 | 4 | 2 | 4 |
| **Total /100** | **84** | **72** | **78** | **67** | **69** | **49** | **86** |

Scores are estimates anchored to cited evidence, NOT official rankings. Our
safety/persistence/CI-breadth edge is real, but ElizaOS leads framework-native
plugin contract and reviewer presentation; our red CI drags CI reliability down.

## 2. Where competitors genuinely beat us

### ElizaOS (#131) — strongest competitor
- **Better plugin contract**: `src/plugin.ts:30-65` standard ElizaOS Plugin/Service/Action
  with `name/similes/parameters/validate/handler`; ours is SK `@kernel_function` +
  filter (native SK, but a less standardized public plugin surface).
- **Better reviewer narrative**: `scripts/demo-edge.ts` + committed
  `logs/demo-edge-transcript.log` + SVG give a product-grade edge demo; ours has
  `sk_edge_demo.py` with equivalent real coverage but presented as test scripts.
- **CI green**: run 51077301807 success vs our failure.
- **Proven overstatements**: CI never runs real MCP/Anvil (`docs/demos.md:57`);
  redaction only masks env-known 64-hex (`src/guards/redact.ts:11,45-54`, README:47);
  missing amount bypasses client budget (`src/guards/limits.ts:128-131`, PoC measured
  `spend.total=0`); not published (`README:15`).

### n8n (#127)
- **Better CI real-E2E integration**: `.github/workflows/ci.yml:40-104` runs Foundry
  + DeployLocal + demo:anvil as a dedicated job; our CI also runs real Anvil via
  showcase.sh, so comparable — but their CI is green and ours is red.
- **Better n8n node packaging**: `INodeType`, `usableAsTool`, credentials, importable workflow.
- **Overstatements**: `npm install n8n-nodes-sic-escrow` fails (404 on npm);
  no client role isolation (`anvil-demo.ts:101-119`); edge only fakeTx.

### LlamaIndex (#120)
- **Better public API breadth and release engineering**: `src/__init__.py:20-28` +
  GitHub Release v0.1.0 with wheel + `publish.yml` OIDC trusted publishing.
  We have no Release (owner authorization required).
- **Hard flaw**: v0.1.0 wheel exports only 5 symbols (missing `SicToolSpec`,
  `SicMcpToolSpec`); PyPI 404; `guards.py:129-143` reads `amount` not `amountUsdc`
  so cap bypassed on real MCP path; `_max_usdc` malformed defaults 5.0 (non fail-closed).

### LangGraph (#121)
- **Better dual-topology StateGraph demo** with `evm_increaseTime` finalize and green
  CI real Anvil E2E (`ci.yml:29-41`, run 50785902855).
- **Hard flaws**: zero unit test files; full `process.env` passthrough + hardcoded
  allow writes=true (`src/sic-tools.ts:42-50`); PR #121 closed.

### PydanticAI (#119)
- **Best one-command clean reproduction**: `scripts/run_demo.sh` pins upstream
  834b12de, auto venv/Anvil/deploy, `docs/demo-output.txt` 5 `[PASS]` deltas.
  We now match this with `showcase.sh` auto-clone/pin (local fix applied).
- **Hard flaw**: zero CI; floating `npx -y`; happy path only.

### CrewAI (#133)
- **Weakest framework authenticity**: `crew.py` builds `Agent/Task/Crew` but
  `grep` finds no `Crew.kickoff()` call; demo calls MCP directly. README claims
  SIC_MAINNET protection but only `cli.py:22` prints the variable; no client
  chain check. README says 5 tests while 19 test functions exist.

## 3. Why a judge could prefer them over us (ranked)
1. Red CI badge on our pushed HEAD (all 5 other CI-enabled competitors green).
2. ElizaOS standard plugin contract + `demo:edge` product narrative.
3. LlamaIndex/PydanticAI Release wheel (install without cloning).
4. n8n/LangGraph CI real Anvil green with compact PASS output.
5. Our PR #126 body stale ("16 tests, Python 3.10-3.12").

## 4. Gap-closing plan (ranked by judge impact × security × feasibility)
1. **P0 CI reliability** — `max-parallel: 2` + `concurrency` + `timeout-minutes`
   applied locally; effectiveness NOT VERIFIED without push. Owner action: push.
2. **P0 PR #126 body** — `PR-126-DRAFT.md` ready; owner action.
3. **P1 Reviewer presentation** — `CHAMPIONSHIP-SHOWCASE.md` + README quick-start
   with real tx/deltas (done locally).
4. **P1 Release wheel** — local wheel/sdist build + clean venv install verified;
   GitHub Release blocked by owner authorization.
5. **P2 Security parity** — our security/persistence/approval already exceeds all six
   on evidence (see audit); no unnecessary feature additions needed.

## 5. Adversarial self-audit findings & fixes (HEAD after c32e0198)

An independent hostile reviewer found 5 CONFIRMED PoC-backed weaknesses in our
own code. All fixed with executable regression tests:

| # | Severity | Finding | Fix | Test |
| --- | --- | --- | --- | --- |
| 1 | High | default InMemory approval store allowed cross-instance replay | `approval_required=True` without `approval_journal` FAILS CLOSED; durable store mandatory | `test_approval_required_without_journal_fails_closed`, `test_two_clients_same_secret_durable_store_no_replay` |
| 2 | High | SK 1.48 drops `isError`; non-JSON / oversized / refusal / forged tx / injection committed budget | strict result classification (1MiB cap, non-JSON fail closed, tx hash regex, refusal/injection check) | `tests/test_mcp_result_classification.py` (4) |
| 3 | High | `resolve_uncertain(commit=False)` freed risk budget → double-spend | `consumed_uncertain_base` permanently counted in cumulative limit | `test_resolve_uncertain_release_never_frees_cumulative_capacity` |
| 4 | High | settlement tools (accept/finalize/refund/cancel/resolve) moved locked USDC with zero budget | read authoritative `task.amount` via `sic_read_task`, reserve it; fail closed if unknown | `test_settlement_tool_reserves_task_amount`, `test_settlement_tool_fails_closed_if_amount_unknown` |
| 5 | High | torn journal tail revived on next append; short writes unchecked; duplicate tokens within same second | truncate torn tail under lock + strict `os.write` check + per-issuance nonce | `test_torn_consumption_line_cannot_revive_after_append` |

Also: `.gitignore` now ignores `*.jsonl` / `*.log`; CI `max-parallel: 2` reduces macOS runner contention (NOT VERIFIED without push).

**Blind judge verdict after fixes:** on security engineering, persistence,
concurrency, real-Anvil CI lifecycle and evidence integrity we now exceed all
six competitors by concrete code evidence. Remaining objective weaknesses:
(1) our pushed CI is still red (macOS 3.13 CANCELLED; requires owner push);
(2) PR #126 body stale (requires owner update);
(3) no GitHub Release wheel (PydanticAI/LlamaIndex have one; owner authorization
required); (4) ElizaOS still leads standard plugin contract + edge demo narrative;
(5) no third-party audit, no mainnet, single-machine file locks.

**Estimated first-place chances:** materially improved by the 5 fixes, but
cannot be claimed while the visible pushed CI is red and PR #126 is stale.
Fixing those two owner-gated items is the highest-leverage path to first place.
