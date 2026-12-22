# Security threat model (AI-assisted integration; not an independent audit)

> This document describes **our integration's** security model. SIC itself is
> AI-reviewed only, not independently audited. Nothing here is a third-party
> security audit or a claim of absolute safety.

## Trust boundaries

| Boundary | Trust assumption | Status |
| --- | --- | --- |
| Agent → Semantic Kernel plugin | Agent is untrusted; all tool calls go through role/key checks | VERIFIED (12 kernel tests, 15 attack scenarios) |
| Plugin → sic-escrow-mcp subprocess | MCP server is external code; pin to `@0.1.0`; schema drift fails closed | VERIFIED (live tools/list, 6 pin tests) |
| MCP server → Base RPC | RPC host may be hostile; URL parsed, chainId probed, secrets redacted | VERIFIED (network matrix, secret tests) |
| On-chain state | Source of truth; receipt tri-state; never assume success | VERIFIED (9 tri-state + 5 recovery tests) |
| SIC contract | External, unaudited, capped; we never modify/deploy it | VERIFIED behavior on local Anvil only |
| Base mainnet | Not contacted by this repo's tests | VERIFIED (no mainnet tx in any demo) |

## Attacker capabilities considered

- A malicious task spec / worker result trying to escalate permissions:
  treated as untrusted data (`injection.py`), never policy input. VERIFIED by tests.
- Role tampering (unknown role, worker→poster ops, observer writes):
  denied before MCP dispatch. VERIFIED (S1/S2/S7/S8, role matrix).
- Direct raw-MCP access bypass:
  raw plugin is private; `_mcp_checked()` returns a guarded proxy. VERIFIED (S3).
  Residual: Python-private `_mcp` is reachable by deliberate introspection — not
  hidden, documented; all public/Agent APIs guarded.
- Replay / duplicate post, claim, submit, accept:
  state-machine guards + terminal-state checks. VERIFIED (S9/S10, C1/C2/C3).
- Forged task id / malformed tool arguments / malformed MCP return:
  pre-dispatch validation, fail closed. VERIFIED (S11/S12/S14).
- Malicious RPC URL with embedded secrets:
  parsed + redacted + local/testnet detection. VERIFIED (S13, 8 secret tests).
- Tampered transaction receipt / evidence SHA256:
  strict bool/int audit; evidence recomputes SHA256 + commit binding. VERIFIED
  (S15, 7 evidence integration tests).
- Concurrent claim/accept races:
  two Workers/Posters via real MCP; exactly one winner; no double payment.
  VERIFIED (C1/C2/C5 on real Anvil).

## Agent roles

Observer (read-only, no key), Poster (post/accept/refund/cancel/assign/finalize/
dispute), Worker (claim/submit/dispute), Arbiter (resolve only). Full 15-tool
matrix is in README and machine-checked against `roles.py`.

## API key lifecycle

Only fake/dev keys appear in tests. A key is forwarded to the MCP subprocess
only for write-capable roles with `allow_writes=True`, per instance, never
printed, never in repr/exception/logs/JSON. No real key is required from users.

## Replay protection

Application-level replay protection: approval tokens are HMAC-signed with a
per-issuance random nonce, TTL, tool name and canonical parameter digest, and
consumed exactly once via a durable cross-process `FileConsumptionStore`
(`approval.py`). On-chain task state is a second line of defence. UNCERTAIN /
NEEDS_RECONCILIATION transactions are never auto-retried, and resolving an
uncertain reservation keeps its exposure counted (`consumed_uncertain_base`).

## Transaction recovery

CONFIRMED (0x1) / FAILED (0x0) / NEEDS_RECONCILIATION (no receipt, timeout,
error, malformed) / INVALID_HASH. Missing receipt is never a failure. Recovery
by tx hash via `recovery.status_by_hash()`. VERIFIED by fault injection.

## Known limitations / NOT VERIFIED

- The SIC contract, MCP server, and founding team are external and unaudited.
- This integration is AI-assisted with self-generated evidence; no independent
  third-party audit was performed.
- Mainnet paths are implemented but intentionally NOT exercised.
- Windows and macOS 3.11/3.12/3.13 unit/CI jobs passed on pushed HEAD
  `2ce1a0f7`; macOS 3.13 was CANCELLED by GitHub runner queue on the last two
  runs (infrastructure, NOT PASS). Local Anvil E2E runs on Ubuntu only.
- Theoretical protection: a user with filesystem access can introspect Python
  private attributes; out of scope for the agent threat model.

## Final hardening

Authorization uses a single frozen config (`client.frozen_config()`); public field mutations after connect cannot change authorization. Budget reservations follow reserve/commit/release/uncertain with exact Decimal USDC parsing. See `verification-report/ultimate-audit/tool-budget-policy.md` for the 15-tool classification. Cross-process persistence is IMPLEMENTED for budget
(`PersistentBudgetLedger`: append-only JSONL + flock + fsync + crash recovery)
and approval token consumption (`FileConsumptionStore`: atomic one-time
consume, token digest only, fail-closed on journal failure). Local-file scope:
multi-machine deployment requires a distributed `ConsumptionStore` (interface
provided) — **ACCEPTED RISK / NOT VERIFIED across hosts**. Transaction recovery
state (tx hash journal) is still in-memory only — **NOT IMPLEMENTED** across
process restarts. Approval tokens are one-time, TTL-bound, tool+parameter-bound
with constant-time HMAC, and never forwarded to MCP.
