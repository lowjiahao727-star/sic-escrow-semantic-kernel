# PR #126 suggested description (LOCAL DRAFT ONLY — do not post without owner approval)

Adds a link to the public Semantic Kernel integration for `sic-escrow-mcp` in the agent-builders table.

Repo: https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel
Submitted for Bounty P1 (issue #111).

- Framework: Microsoft Semantic Kernel (15 protected kernel functions, `FUNCTION_INVOCATION` filter, real `kernel.invoke()` calls).
- Official MCP: `npx -y sic-escrow-mcp@0.1.0` (pinned version, live `tools/list` parity test).
- Safe by default: read-only / no signing key unless `SIC_MCP_ALLOW_WRITES`; Base mainnet refused unless `SIC_MAINNET` opt-in; explicit contract addresses required (no silent mainnet default); NoRedirect RPC; secret redaction.
- Four-role least privilege (poster/worker/arbiter/observer) enforced on a single frozen config; one-time HMAC approval tokens with durable cross-process consumption.
- Financial safety: exact Decimal USDC 6-decimal parsing, durable JSONL budget ledger (per-tx/cumulative/daily/rate/approval, UNCERTAIN exposure counted, cross-process lock).
- One-command local Anvil demo (`./scripts/showcase.sh`): two SK Agents post→claim→submit→accept + dispute→resolve/cancel/refund edge lifecycle, real USDC balance deltas, concurrency 5/5, fault injection 6/6.
- 302 tests passing locally; Ruff/Mypy clean; wheel/sdist build + clean venv install verified; CI matrix Ubuntu/macOS/Windows × Python 3.11–3.13 (last pushed run `51077541325`: e2e + 9 jobs success, macOS 3.13 CANCELLED by GitHub runner queue — NOT claimed green).
- AI-assisted, self-generated evidence; no third-party audit; no mainnet transaction or real funds used.

NOTE: Replace the older PR body ("16 tests, Python 3.10-3.12") with the above before final review. This file is a local draft only; no official PR was modified.
