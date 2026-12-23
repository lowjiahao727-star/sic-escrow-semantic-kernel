# Championship competitor matrix (evidence-based, HEAD 8cf361ce)

Evidence sources: Issue #111 comments (93), GitHub Actions API, shallow clones
read file-by-file in /tmp/champ-*, and local reproduction outputs. All findings
below are backed by concrete file/line or CI run IDs. Estimated ranking only —
NOT an official result. No competitor code copied.

## 1. Per-competitor: 3 strengths + ≥3 evidence-backed weaknesses

### Sobkq/sic-escrow-elizaos (PR #131, HEAD 4c29f29) — strongest overall
**Strengths**
1. `scripts/demo-edge.ts:138-276` + `logs/demo-edge-transcript.log`: dispute→resolve 60%, finalize, refund, cancel with evm_increaseTime and exact deltas, "ALL EDGE SCENARIOS PASSED".
2. `src/guards/spend.ts:37-47,201-239` + `test/spend.test.ts:113-151`: JSONL+fsync+lock cross-process budget, concurrent & crash-restart tests; `src/mcp.ts:94-157` env allowlist.
3. CI green: run `51077301807` (Node 24/26 jobs success), 165/165 `npm test`.

**Weaknesses (proven)**
1. `src/guards/limits.ts:128-131,193-197`: missing amount field returns `spend=null`; `node --input-type=module` PoC gave `isError=false, spend.total=0` — client cumulative cap bypassed on amount omission.
2. `.github/workflows/ci.yml:35-45`: no demo/anvil/foundry in CI; `e2e.test.ts:1-3` is a mock caller. Green CI does not re-verify chain E2E.
3. `package.json:42-44` requires Node>=24; `README.md:15` "not published yet"; `scripts/mainnet-check.ts` uses floating `npx -y` and is manual, not CI.

### miprojt-ui/sic-escrow-pydanticai (PR #119, HEAD 3ae19b3)
**Strengths**
1. `examples/two_agent_demo.py:167-208` + `docs/demo-output.txt:18-44`: two real PydanticAI Agents, independent MCP servers/signers, 5 `[PASS]` deltas from poster -5 / worker +4.975 / treasury +0.025.
2. `scripts/run_demo.sh:10-108`: one-command clean clone, pinned upstream 834b12de, auto venv + Anvil + deploy.
3. `docs/mainnet-readonly.txt:1-113`: real Base read-only smoke (chainId 8453, writesEnabled false, 9 tasks).

**Weaknesses (proven)**
1. No `.github/` directory; GitHub Actions total_count=0.
2. `toolset.py:237` + `run_demo.sh:108` use floating `npx -y sic-escrow-mcp`; `fastmcp`/`mcp` imported but not declared in `pyproject.toml:23-25`.
3. `two_agent_demo.py:186-206` happy path only; no dispute/resolve/finalize/refund/cancel on-chain; `run_demo.sh:108` overwrites `docs/demo-output.txt` on every run.

### gauravrajpurohit110-star/n8n-nodes-sic-escrow (PR #127, HEAD aa7fe69)
**Strengths**
1. `.github/workflows/ci.yml:11-104` + run `50754607175`: dual job (unit-and-stdio Node20/22 + anvil-e2e Foundry+DeployLocal), all success, README:99-135 shows 4 tx + `100=99.50+0.50`.
2. `nodes/SicEscrow/SicEscrow.node.ts:100-174` real INodeType `usableAsTool`, 15 operations, importable workflow JSON.
3. `validation.ts:44-64,240-263,415-457` env scrub + probeChainId + chain safety; `package.json:47` pins 0.1.0.

**Weaknesses (proven)**
1. `scripts/demo.ts:20-31,52-136`: without Anvil degrades to `SIMULATED_TX_*` mock server.
2. `mock-sic-mcp-server.ts:329-349` + `anvil-demo.ts:157-185`: edge lifecycle returns fakeTx only, no on-chain settlement.
3. `anvil-demo.ts:101-119`: no client-side role isolation (both configs expose all 15 tools); `anvil-demo.ts:40-58` needs external `SIC_BROADCAST_ROOT`.

### tuantuan0218/sic-langgraph (PR #121, HEAD closed/unmerged)
**Strengths**
1. CI run `50785902855` + `.github/workflows/ci.yml:21-41`: real Anvil E2E in CI, 4/4 exact deltas (`poster -2 / worker +1.99 / fee +0.01 / escrow 0`).
2. `src/graph.ts:16,99-216`: real LangGraph StateGraph two topologies + `evm_increaseTime` finalize.
3. `npm install && npm run demo` one-command, `src/anvil.ts:47-120` auto deploy.

**Weaknesses (proven)**
1. Zero test files (`package.json:10-13` only demo/demo:dry/typecheck).
2. `src/sic-tools.ts:42-50` passes full `process.env`, both roles expose all 15 tools; `src/sic-tools.ts:28-33` floating `npx -y`.
3. `src/graph.ts:97-220` only accept+finalize; regex-extracted feeBps with hardcoded fallback; PR #121 closed.

### lazarus426666/sic-escrow-llamaindex (PR #120)
**Strengths**
1. `src/sic_llamaindex/agent.py:31-33,114-154` real ReActAgent + `BaseToolSpec` (`spec.py`, `mcp_spec.py`), 4 roles, CI 3.10-3.13 green run `50742500241`, 61 tests local.
2. `demo/anvil-mcp-run-2026-12-21.txt:1-15` real MCP run deltas + `demo/base-readonly-run-2026-12-21.txt` Base read-only 5/5.
3. `scripts/run_anvil_demo.sh` pinned upstream, `.github/workflows/publish.yml` wheel/Release pipeline.

**Weaknesses (proven)**
1. `.github/workflows/ci.yml:8-22` only `pytest -q`; no Anvil/MCP in CI; `tests/test_negative_paths.py` uses fake `EscrowSession` with state names `claimed`/`completed` differing from real contract `Assigned`/`Accepted`.
2. `guards.py:129-143` `_extract_amount_usdc` reads `arguments["amount"]` (base units), while real MCP uses `amountUsdc`; `mcp_spec.py:147-150` tools/call never calls `check_call`; `tools.py:150` passes `{**os.environ}`.
3. `tools.py:32` / `mcp_spec.py:23` floating `npx -y`; `examples/mcp_two_agent_demo.py:118-172` bypasses library API with custom `McpClient(shell=True)`.

### lazarus426666/sic-escrow-crewai (PR #133)
(From prior full read: `crew.py` real CrewAI Agent/Crew/Task, 19 tests CI green run `51009907605`; weaknesses: `deploy_local.sh` defaults to author machine `/srv/workspace/anvil-lab`, `OfflineLLM` stub + round-trip bypasses CrewAI tool loop, `mcp_client.py` passes full `os.environ`.)

## 2. Why a judge might choose them over us
1. **Red CI badge**: latest pushed run `51077541325` overall failure (macOS 3.13 CANCELLED by GitHub runner queue, steps=0) vs ElizaOS/n8n/LangGraph/LlamaIndex/CrewAI green. Even though e2e + 9 jobs passed, the top-level red is the first thing seen.
2. **PR #126 body stale**: still says "16 tests, Python 3.10-3.12" (local draft `PR-126-DRAFT.md` prepared; owner must update).
3. **Presentation**: ElizaOS has `demo-edge` product narrative + SVG; PydanticAI/LangGraph paste a compact PASS block with tx/deltas at README top (we added this locally).
4. **Ecosystem**: ElizaOS is explicitly named first in Issue #111; Semantic Kernel is a valid "different framework" but not in the example list.

## 3. Our concrete advantages (evidence)
- Only project whose CI executes full real-Anvil + real-MCP + SK native `kernel.invoke` showcase including edge lifecycle (`sk_edge_demo.py` 8 calls, `sk_agent_demo.py` 4 calls, `showcase.sh` 11 stages).
- Strongest security boundary: frozen authorization + durable cross-process budget (UNCERTAIN counted) + durable one-time approval consumption + exact Decimal + NoRedirect + redaction + 15 attack checks.
- Missing amount CANNOT bypass budget (`test_missing_amount_cannot_bypass_budget`, unlike ElizaOS proven weakness).
- Pinned MCP 0.1.0 + live tools/list parity (unlike PydanticAI/LlamaIndex/LangGraph/CrewAI).
- independent evidence verifier (`scripts/verify_evidence_manifest.py`) + 302 tests + 3OS×3Py matrix.

## 4. Fixes applied in this championship sprint (local only)
- README judge quick-start with real tx hashes + USDC deltas; REPRODUCE.md rebound to real HEAD/302 tests (replaced stale d95294ab/213 passed).
- SECURITY.md corrected (durable budget/approval now implemented; macOS cancelled honest).
- PR #126 local draft description prepared.
- CI e2e timeout + accurate stage name; concurrency group + test timeout (effect NOT VERIFIED: no push).
- Competitor-derived attack regression `test_missing_amount_cannot_bypass_budget`.

## 5. Strict judge rejection checklist
| Possible rejection reason | Status | Evidence / action |
| --- | --- | --- |
| CI red on latest pushed HEAD | OPEN (external infrastructure + no push authorization) | macOS 3.13 cancelled steps=0; cannot fix without push/run |
| PR #126 stale body | OPEN (owner action) | `PR-126-DRAFT.md` ready |
| No third-party audit | ACCEPTED RISK | disclosed in README/SECURITY |
| 15 attacks are unit/fake-MCP | MITIGATED (honest label) | real Anvil checks in sk_edge/concurrency/recovery |
| Docs inconsistent with HEAD | FIXED locally | README/REPRODUCE/SECURITY synced; verifier ok |
| Multi-machine approval consistency | ACCEPTED RISK | pluggable ConsumptionStore interface |
| Cross-process tx recovery journal | NOT IMPLEMENTED | disclosed |
