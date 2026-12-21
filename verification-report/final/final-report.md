# Round-2 final report

> AI-assisted. All numbers from commands actually executed; no fabricated results.

- Tests: **190 passed, 0 failed** (`pytest tests/ -q`).
- Ruff: clean; Mypy: clean (19 source files).
- CI: run 50840695885 — all 4 jobs success (3.11/3.12/3.13 + E2E).
- Kernel bypass: FOUND (raw MCP tools registered on agent Kernel) and FIXED
  (protected registration + invocation filter); 10 real kernel.invoke tests pass.
- MCP version: single pinned 0.1.0 shared by runtime and schema test; 6 tests.
- Audit: exact hash/receipt counts, unique hashes, non-negative integers, address
  checks; 25 tests incl. malicious data; real Anvil audit PASS.
- Secret protection: URL/repr/exception redaction, per-agent key isolation; 12 tests.
- Network: local/sepolia/mainnet matrix; 27 tests across network test files.
- Role matrix: README auto-checked against code; 3 tests.
- Reliability: status-by-hash, NEEDS_RECONCILIATION, no blind retry; 17 tests.
- Scorecard integrity: commit binding, SHA256, stale/empty rejection; 7 tests.
- verify-all.sh: VERIFY_ALL_PASS, scorecard 10/10, no mainnet transaction.
- No real keys, no mainnet tx, no new bounty comment, no PR modification.

Remaining NOT VERIFIED: mainnet 1 USDC round trip (no funds), independent
third-party security audit (out of scope). See each JSON in this directory.
