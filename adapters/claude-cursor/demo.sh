#!/usr/bin/env bash
# One-command Claude/Cursor adapter demo: local Anvil lifecycle (mock USDC).
# Reuses the root quickstart.sh; no model API key, no mainnet.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
exec "$ROOT/scripts/quickstart.sh"
