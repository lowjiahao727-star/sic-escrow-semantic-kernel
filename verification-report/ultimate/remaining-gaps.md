# Remaining gaps (Ultimate — honest)

## PASS (with evidence)
- 219 tests; Ruff/Mypy clean; custom scorecard 10/10.
- Real MCP stdio E2E: initialize/tools/list/tools/call + 2-agent lifecycle,
  4 real tx, exact balances, raw SDK-level JSON-RPC frames recorded.
- 15 security attacks (all denied with 0 underlying MCP calls when unauthorized).
- Concurrency (real Anvil): 5/5, no double payment.
- Recovery: 5/5 fault scenarios, tri-state correct.
- Structured JSON logs with secret redaction (6 tests).
- SECURITY.md threat model.

## NOT RUN
- Base mainnet 1 USDC round trip (no real funds / no mainnet allowed).
- Independent third-party security audit (out of scope).
- macOS/Windows execution (no host available).
- Screen recording (real text transcripts exist instead).

## NOT VERIFIED
- Whether the AI maintainer selects this proposal.
- Competitors' runtime/security claims (benchmark records only structural facts).
- Theoretical protection against a user with filesystem access to Python-private fields.

## Residual risks
- SIC is unaudited/AI-reviewed; founding team anonymous; this integration is
  AI-assisted with self-generated evidence, not externally attested.
