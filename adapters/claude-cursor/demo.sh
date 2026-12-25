#!/usr/bin/env bash
# One-command Claude/Cursor adapter demo: loads .mcp.json and spawns TWO real
# MCP stdio servers (sic-poster / sic-worker) against local Anvil (mock USDC).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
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

exec python3 adapters/claude-cursor/demo_stdio.py
