# Final quality report — Deep Vulnerability Audit (AI-assisted, not third-party)

## Confirmed vulnerabilities found & fixed (11)
See confirmed-findings.json. Highlights:
- SDK-level objects falsely labeled as raw MCP wire frames -> TRUE wire capture added.
- Recovery 5/5 false confidence -> REAL fault injection (6/6).
- Concurrency weak assertions -> exact state/receipt/revert + shared session + 4-party (5/5).
- CI never ran full Showcase -> e2e now runs showcase.sh + verify-all; cross-platform matrix.
- Secret leaks: path credentials, exceptions, tracebacks, JSON/audit events,
  MCP stderr -> all redacted at emission; 6 regressions.
- PHASE2: frozen config (role mutation), chain re-probe before writes (HIGH),
  no-info/receipt-conflict classify, strict input types, no-redirect RPC, frame caps.
- CRITICAL bug found during fix: dataclass field default=function bound as instance
  method, breaking all writes -> fixed in __post_init__.

## Tests that were giving false confidence
- old recovery 5/5 (pure-function/lambda stubs), old concurrency 5/5 ('tx' in dict),
  old 'raw' wire frames (SDK objects), CI green without full Showcase.

## Remaining risks
- SIC unaudited/AI-reviewed; this integration AI-assisted, self-generated evidence;
  no independent third-party audit, no 100% security claim.
- Mainnet paths NOT RUN (no real funds). macOS/Windows E2E: unit/import/tests PASS on
  all 3 OS; Anvil E2E on Ubuntu only (Foundry platform differences documented).
- Python-private client._mcp reachable by deliberate introspection (documented).
- Chain reorg behavior NOT VERIFIED.

## Final verification
- 238 tests pass (Ubuntu, macOS, Windows x Python 3.11/3.12/3.13).
- Ruff clean; Mypy clean (21 modules); Scorecard 10/10; evidence validator ok.
- CI run 50978256475: e2e success, 6 test jobs success, 3 macOS queued (runner wait;
  earlier run with same code: macOS 3.11/3.12/3.13 all success).
- No mainnet transaction, no real keys, no fabricated evidence.
