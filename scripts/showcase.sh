#!/usr/bin/env bash
# One-command First-Place showcase: local Anvil + two-agent lifecycle + security
# attacks + receipt faults + evidence tampering + summary report.
# NEVER connects to or writes to Base mainnet; no real funds or keys.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export SIC_MCP_ALLOW_WRITES=false
unset SIC_MAINNET || true
export PATH="$HOME/.foundry/bin:$PATH"
SIC_REPO="${SIC_REPO:-$ROOT/../sic-escrow}"
SIC_REF="${SIC_REF:-834b12def092c0008672f57defca35391e0a1e04}"
if [ ! -d "$SIC_REPO/.git" ]; then
  git clone -q https://github.com/siccfo/sic-escrow.git "$SIC_REPO"
fi
git -C "$SIC_REPO" fetch -q origin "$SIC_REF"
git -C "$SIC_REPO" checkout -q --detach "$SIC_REF"
if [ ! -d "$SIC_REPO/lib/forge-std" ] || [ ! -d "$SIC_REPO/lib/openzeppelin-contracts" ]; then
  (cd "$SIC_REPO" && forge install foundry-rs/forge-std@v1.11.0 OpenZeppelin/openzeppelin-contracts@v5.3.0 >/dev/null 2>&1)
fi
[ -d "$SIC_REPO/sdk/node_modules" ] || (cd "$SIC_REPO/sdk" && npm install --no-fund --no-audit >/dev/null 2>&1)
export SIC_REPO

SUMMARY="verification-report/showcase-summary.txt"
: > "$SUMMARY"
log() { printf '\n== %s ==\n' "$*" | tee -a "$SUMMARY"; }
step() { printf '  %s\n' "$*" | tee -a "$SUMMARY"; }

log "Environment"
python3 --version | tee -a "$SUMMARY"
node --version | tee -a "$SUMMARY"
forge --version 2>/dev/null | head -1 | tee -a "$SUMMARY"
anvil --version 2>/dev/null | head -1 | tee -a "$SUMMARY"
echo "git HEAD: $(git rev-parse HEAD)" | tee -a "$SUMMARY"
echo "SIC_MAINNET unset; local Anvil only" | tee -a "$SUMMARY"

log "1/11 Unit + security + integration tests"
python3 -m pytest tests/ -q --tb=no 2>&1 | tail -2 | tee -a "$SUMMARY"

log "2/11 Ruff + Mypy"
python3 -m ruff check src/ tests/ --output-format concise | tail -1 | tee -a "$SUMMARY"
python3 -m mypy src/sic_semantic_kernel --ignore-missing-imports 2>&1 | tail -1 | tee -a "$SUMMARY"

log "3/11 Security attack showcase (15 scenarios)"
python3 examples/security_showcase.py 2>/dev/null | tee -a "$SUMMARY"

log "4/11 Local Anvil two-agent lifecycle (SK write tools)"
python3 examples/sk_writes_demo.py --execute 2>&1 | tail -8 | tee -a "$SUMMARY"

log "5/11 SDK settlement + independent audit"
python3 examples/two_agent_demo.py --execute 2>&1 | tail -6 | tee -a "$SUMMARY"
python3 examples/audit_demo.py --execute 2>&1 | grep -E "Overall|RECEIPTS_OK|AUDIT_PASS" | tee -a "$SUMMARY"

log "6/11 Full escrow lifecycle (real Anvil)"
python3 examples/lifecycle_demo.py 2>&1 | tail -8 | tee -a "$SUMMARY"

log "7/11 Framework-native SK Agent execution (kernel.invoke)"
python3 examples/sk_agent_demo.py 2>&1 | tail -6 | tee -a "$SUMMARY"

log "7b/11 SK plugin real Anvil edge lifecycle (dispute/resolve/cancel/refund)"
python3 examples/sk_edge_demo.py 2>&1 | tail -10 | tee -a "$SUMMARY"

log "8/11 REAL MCP stdio E2E (initialize/tools/list/tools/call)"
python3 examples/real_mcp_e2e.py 2>&1 | tail -6 | tee -a "$SUMMARY"

log "9/11 Concurrency & race conditions (real Anvil)"
python3 examples/concurrency_demo.py 2>&1 | tail -6 | tee -a "$SUMMARY"

log "10/11 Transaction fault recovery"
python3 examples/recovery_fault_demo.py 2>&1 | tail -6 | tee -a "$SUMMARY"

log "11/11 Evidence-driven scorecard"
python3 -m sic_semantic_kernel.scorecard --allow-not-verified 2>&1 | tee -a "$SUMMARY" | tail -1
printf 'SCORECARD NOTE: C10 NOT VERIFIED (no CI run for local HEAD); default scorecard CLI exits non-zero.\n' | tee -a "$SUMMARY"

log "SHOWCASE_PASS — all stages executed locally; no mainnet transaction was sent."
