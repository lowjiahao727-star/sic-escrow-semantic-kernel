#!/usr/bin/env bash
# Canonical clean-clone acceptance verifier for SIC issue #111.
# Runs the full local-Anvil showcase, the strict regression suite, and the
# independent evidence-manifest verifier. Never sends a Base mainnet tx.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
export PATH="$HOME/.foundry/bin:$PATH"
unset SIC_MAINNET || true
export SIC_MCP_ALLOW_WRITES=false

printf '\n== SIC issue #111 canonical verification ==\n'
printf 'repo: %s\n' "$ROOT"
printf 'mainnet: disabled\n'
printf 'writes: dry-run by default; local demos opt in explicitly\n'

bash "$ROOT/scripts/showcase.sh"
bash "$ROOT/scripts/verify-all.sh"
python3 "$ROOT/scripts/verify_evidence_manifest.py"

printf '\nCANONICAL_VERIFY_PASS — local Anvil lifecycle, safety checks, regression suite, and evidence integrity passed.\n'
