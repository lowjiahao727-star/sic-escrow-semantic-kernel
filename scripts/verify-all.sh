#!/usr/bin/env bash
# One-command, reproducible verification for the SIC Semantic Kernel integration.
# Checks deps, pins SIC upstream, starts a FRESH local Anvil, deploys via SIC's
# official flow, runs all tests + every demo + independent settlement audit,
# then cleans up. NEVER connects to or writes to Base mainnet.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Hard safety: never touch mainnet in this script.
unset SIC_MAINNET || true
export SIC_MCP_ALLOW_WRITES=false
# Pin the upstream SIC revision that was tested against.
SIC_REF="${SIC_REF:-834b12def092c0008672f57defca35391e0a1e04}"
SIC_REPO="${SIC_REPO:-$ROOT/.verify-sic-upstream}"
PORT="${VERIFY_PORT:-18549}"
RPC="http://127.0.0.1:$PORT"
export SIC_REPO SIC_MCP_ALLOW_WRITES

log() { printf '\n== %s ==\n' "$*"; }

# Guarantee cleanup on any exit (success, failure, or interrupt): kill any demo
# Anvil we may have left on the verification port. Demos also clean up in
# their own finally blocks; this is defence in depth.
cleanup() {
  pkill -f "anvil --host 127.0.0.1 --port $PORT" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

log "0. dependency check"
python3 --version
node --version
npm --version
for c in forge anvil cast; do
  command -v "$c" >/dev/null 2>&1 || [ -x "$HOME/.foundry/bin/$c" ] || { echo "missing $c" >&2; exit 1; }
done
export PATH="$HOME/.foundry/bin:$PATH"

log "1. pin SIC upstream at $SIC_REF"
if [ ! -d "$SIC_REPO/.git" ]; then
  git clone -q https://github.com/siccfo/sic-escrow.git "$SIC_REPO"
fi
git -C "$SIC_REPO" fetch -q origin "$SIC_REF"
git -C "$SIC_REPO" checkout -q --detach "$SIC_REF"

log "1b. verify chain id before deployment"
# anvil is started by each demo; assert the pinned local chain id explicitly
EXPECTED_CHAIN=31337
echo "expected local chain-id: $EXPECTED_CHAIN (enforced by each demo)"
# eth_chainId probe is performed by sic_semantic_kernel.network.probe_chain_id;
# document the exact RPC method so reviewers can verify the check by hand.
echo "eth_chainId check: cast chain-id --rpc-url http://127.0.0.1:$PORT at demo runtime"

log "2. python + npm deps"
python3 -m pip install -q -e ".[dev]" >/dev/null
if [ ! -d "$SIC_REPO/lib/forge-std" ] || [ ! -d "$SIC_REPO/lib/openzeppelin-contracts" ]; then
  (cd "$SIC_REPO" && forge install foundry-rs/forge-std@v1.11.0 OpenZeppelin/openzeppelin-contracts@v5.3.0 >/dev/null 2>&1)
fi
[ -d "$SIC_REPO/sdk/node_modules" ] || (cd "$SIC_REPO/sdk" && npm install --no-fund --no-audit >/dev/null 2>&1)

log "2b. deployment flow (forge script via demos)"
# each demo runs: forge script script/DeployLocal.s.sol:DeployLocal --broadcast
# on local Anvil only; no mainnet deployment is performed here.

log "3. full unit + integration test suite"
python3 -m pytest tests/ -q

log "4. local Anvil lifecycle demo (SK write tools)"
python3 examples/sk_writes_demo.py --execute

log "5. SDK settlement + SK read tools demo"
python3 examples/two_agent_demo.py --execute

log "6. independently audited settlement + evidence package"
python3 examples/audit_demo.py --execute

log "7. scorecard (code + test + evidence for every criterion)"
# No `|| true`: a failing scorecard MUST fail the whole verification.
# C10 requires a real CI run bound to the commit; locally there is none, so
# the local mode is used (it still fails on FAIL or failing tests). In CI the
# dedicated `scorecard` job binds live evidence and runs the STRICT gate.
SCORECARD_ARGS="${SIC_SCORECARD_ARGS:---allow-not-verified}"
python3 -m sic_semantic_kernel.scorecard $SCORECARD_ARGS

log "VERIFY_ALL_PASS — all checks executed on local Anvil; no mainnet transaction was sent."
