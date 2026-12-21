# Ultimate competitive report (honest, evidence-based)

## Where we have clear advantages (verified)
- REAL MCP stdio E2E: initialize/tools/list/tools/call on the actual pinned npm
  package, full 2-agent lifecycle, 4 real tx, exact balance reconciliation,
  raw SDK-level JSON-RPC frames saved (real-mcp-e2e.json, 8/8 checks PASS).
- Security: 15 attack scenarios with real input/output/MCP-call counts/source
  locations; unauthorized calls = 0 underlying MCP calls (showcase.json).
- Concurrency on real Anvil: 5/5 (two workers claim / two posters accept, exactly
  one winner, no double payment) — concurrency-report.json.
- Recovery: 5/5 fault tri-state correct — recovery-report.json.
- Evidence integrity: custom scorecard runs full suite + commit/SHA256/stale
  checks; 10/10 PASS, cannot be faked by file presence (evidence tests).
- One-command reproduction: `./scripts/showcase.sh` 9 stages, SHOWCASE_PASS;
  REPRODUCE.md with real versions/commands/outputs/exit codes.
- CI: run 50859744271, 4/4 jobs success (3.11/3.12/3.13 + e2e).

## Where we still lag
- First-post advantage: lazarus posted earlier with a very long single proposal.
- Our demo/ directory naming differs (we use examples/*demo.py) — structural
  benchmark showed demo/ absent in our repo root.
- rank 2/44 is a proxy metric, not the maintainer's score.

## Insufficient evidence (NOT VERIFIED)
- Competitors' runtime/security capabilities (we only checked public repo
  structure; never ran their code and won't fabricate results).
- macOS/Windows execution; mainnet behavior; AI maintainer's preference.

## Improvements most likely to help official review
- Ensure the reviewer can run `./scripts/showcase.sh` and see SHOWCASE_PASS.
- Link real-mcp-e2e.json + security-attacks.json + concurrency-report.json in
  the final #111 update (NOT auto-posted; human decision).
- Keep the honest disclosure (AI-assisted, not audited) — trust over hype.

## Serious security issues remaining?
None found in the agent-facing authorization paths after three rounds of fixes
(two real bypasses found and fixed). Residual: Python-private `client._mcp`
reachable by deliberate introspection; documented, public/Agent APIs guarded.

## Ready to submit final version?
Technically yes from our side: all tests/CI green, evidence complete, no mainnet
tx, no fake claims. Selection remains the maintainer's decision.
