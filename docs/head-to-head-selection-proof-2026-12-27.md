# Head-to-head selection proof — 2026-12-27

This document records an independent comparison against the current Dankezo submission using the same publisher-facing acceptance criteria for SIC escrow issue #111.

## Protocol

- Do not modify either repository.
- Use each repository's documented canonical verification command.
- Treat network/dependency failures as run-history, not code failures, and retry once before judging.
- Compare the framework-native integration, not only shared contract behavior.

## Dankezo independent run

Repository: `https://github.com/dankezo/sic-escrow-langchain.git`

- Clean-clone HEAD: `bbcf1c05471208ba32a38333b8608862f93f0e47`
- Package version: `0.3.1`
- Canonical command: `npm run verify`
- Result: `SIC_VERIFY_PASS`
- Tests: `52 passed, 0 failed`
- Build and typecheck: passed
- Local Anvil demo: passed
- Demo settlement: accept and dispute/resolve with exact balance assertions
- Demo output: `DEMO OK: LangChain poster + LlamaIndex worker + arbiter profile`
- Independent rerun transcript SHA-256: `18b5b392b7c040e1860105e2e40135bbcbc1f6c1a4ab517d0402ab182d5f79e3`

The first attempt stopped while fetching the pinned OpenZeppelin dependency with a Git object-transfer error. The exact documented command was rerun without changing source and passed; the dependency-fetch failure is retained as run history rather than counted as a product failure.

### Framework-native observation

Dankezo's canonical `examples/demo.ts` creates the shared toolset and invokes registered tools through `found.invoke(input)`. Its own final success line identifies the scenario as a LangChain poster, LlamaIndex worker, and arbiter profile. This is a strong multi-framework/core demonstration, but the canonical round trip is not a dedicated LangChain-only agent loop.

## Semantic Kernel independent run

Repository: `https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git`

- Evidence source HEAD: `96625d79ba89cc2cf749b8e91ad283aa8b6727bc`
- Canonical command: `./verify.sh`
- Clean-clone result: `470 passed, 10 warnings`
- `SK_WRITES_PASS`
- `SK_AGENT: PASS`
- `SK_EDGE: PASS`
- `REAL_MCP_E2E: PASS`
- `CONCURRENCY: 5/5 PASS`
- `RECOVERY: 6/6 PASS`
- `SHOWCASE_PASS`
- `VERIFY_ALL_PASS`
- `CANONICAL_VERIFY_PASS`
- Settlement: poster `-1.000000 USDC`, worker `+0.995000 USDC`, fee `+0.005000 USDC`, escrow `0`
- Remote C10 binding: green CI run `52095671054`
- Independent clean-clone transcript SHA-256: `ef7184f0b101899a9f9a42138540dde25ddaf145482dfeaef9c57a757ab538b1`

The Semantic Kernel proof exercises the four write lifecycle operations through `kernel.invoke` and separately covers the edge/recovery/concurrency paths. The run intentionally reports local `9/10` because C10 is bound to remote CI rather than relabeled as a local pass.

## Publisher-facing comparison

| Criterion | Dankezo / LangChain | Semantic Kernel | Evidence advantage |
|---|---|---|---|
| Public MIT repository | Pass | Pass | Tie |
| Upstream `sic-escrow-mcp` integration | Pass | Pass | Tie |
| One-command local Anvil lifecycle | Pass | Pass | Tie |
| Exact settlement reconciliation | Pass | Pass | Tie |
| Safety/read-only/dry-run/verification | 52 tests and strong core controls | 470 tests plus SK-specific, edge, recovery, and concurrency checks | Semantic Kernel |
| Framework-native target integration | Multi-framework tool core; canonical demo mixes LangChain + LlamaIndex | Dedicated Semantic Kernel `kernel.invoke` path | Semantic Kernel |
| Breadth | 16 tools, multiple adapters | 15 MCP tools focused on Semantic Kernel | Dankezo |
| Historical publisher confidence | W1–2 track record and prior settlement history | Newer submission without that historical advantage | Dankezo |
| Reviewer reproducibility | `npm run verify`, green independent rerun | `./verify.sh`, green clean clone plus remote CI | Slight Semantic Kernel |

## Selection conclusion

The independent run confirms that Dankezo is a real, strong submission; it does not produce a failure-based reason to disqualify it.

For a generic multi-framework tooling award, Dankezo remains the safer historical choice. For the specific goal of selecting the strongest **framework-native integration**, the evidence now supports Semantic Kernel as the stronger candidate:

1. The requested framework is exercised directly through `kernel.invoke`, not merely exposed through a shared adapter layer.
2. The proof is substantially deeper: 470 tests, explicit SK agent/edge paths, real MCP stdio, concurrency, recovery, and exact settlement reconciliation.
3. The proof is clean-clone reproducible and independently binds the remote CI criterion.
4. The result is directly reviewable with one command and does not require an LLM key or a mainnet transaction.

This document does not claim that the publisher has selected a winner. It records the factual basis for asking the publisher to place Semantic Kernel above Dankezo on framework-native fit and evidence depth.
