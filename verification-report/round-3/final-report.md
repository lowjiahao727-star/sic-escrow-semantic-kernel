# Final report (Round 3 — AI-assisted, evidence from real execution)

- Tests: **213 passed, 0 failed** (`pytest tests/ -q`).
- Ruff: clean. Mypy: clean (19 source files).
- Scorecard: **10/10 PASS**, evidence-driven (commit/SHA256/stale detection).
- CI: run 50847363821 — all 4 jobs success (3.11/3.12/3.13 + e2e).
- verify-all.sh: VERIFY_ALL_PASS (local Anvil, no mainnet).
- Kernel: independent review found & fixed two real bypass paths (raw tools on
  agent Kernel in Round2; `_mcp_checked()` raw plugin in Round3). All public and
  Agent call paths now guarded; 12 kernel-auth tests pass.
- Receipt tri-state: CONFIRMED / FAILED / NEEDS_RECONCILIATION / INVALID_HASH.
  Missing receipt is never a failure; no blind retry. 9 tri-state tests.
- agents.py repr: redacts rpc_url (fake token/api_key tests pass).
- Audit: strict types (bool task_id/receipt rejected), 29 tests.
- MCP version: pinned 0.1.0 shared by runtime + schema test; live tools/list PASS.

## Not run / not verified
- Base mainnet 1 USDC round trip: NOT RUN (no real funds allowed).
- Independent third-party security audit: NOT RUN (out of scope).
- Residual: Python-private `client._mcp` is reachable by intentional introspection;
  all public/Agent APIs are guarded. Documented, not hidden.
- This is a custom scorecard, NOT an official SIC score; AI-assisted, NOT audited.
