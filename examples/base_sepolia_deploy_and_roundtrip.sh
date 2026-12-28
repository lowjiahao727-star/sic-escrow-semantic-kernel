#!/usr/bin/env bash
# Base Sepolia (84532) one-command deploy + Post->Claim->Submit->Accept.
# Hard-refuses Base mainnet (8453). Uses TEST ETH and CIRCLE TEST USDC only.
#
# Required env:
#   SIC_SEPOLIA_KEY   dedicated testnet private key (0x...)
#   SIC_TEST_ADDRESS  optional; defaults to the address derived from SIC_SEPOLIA_KEY
#   SIC_SEPOLIA_RPC   optional; default https://base-sepolia-rpc.publicnode.com
#   SIC_USDC_ADDRESS  optional; default Circle test USDC 0x036CbD53842c5426634e7929541eC2318f3dCF7e
#   SIC_REPO          optional; path to sic-escrow checkout with DeployBaseSepolia.s.sol
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SIC_REPO="${SIC_REPO:-$ROOT/../sic-escrow}"
RPC="${SIC_SEPOLIA_RPC:-https://base-sepolia-rpc.publicnode.com}"
USDC="${SIC_USDC_ADDRESS:-0x036CbD53842c5426634e7929541eC2318f3dCF7e}"
KEY="${SIC_SEPOLIA_KEY:-}"
ADDR="${SIC_TEST_ADDRESS:-}"

: "${KEY:?set SIC_SEPOLIA_KEY to a dedicated testnet private key}"
export PATH="$HOME/.foundry/bin:$PATH"

CHAIN_ID="$(python3 - "$RPC" <<'PY'
import json,sys,urllib.request
req=urllib.request.Request(sys.argv[1],data=b'{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}',headers={"Content-Type":"application/json"})
print(int(json.load(urllib.request.urlopen(req,timeout=15))["result"],16))
PY
)"
if [ "$CHAIN_ID" != "84532" ]; then
  echo "REFUSED: expected Base Sepolia 84532, got $CHAIN_ID" >&2
  exit 1
fi
if [ "${USDC,,}" = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913" ]; then
  echo "REFUSED: Base mainnet USDC address" >&2
  exit 1
fi

if [ -z "$ADDR" ]; then
  ADDR="$(cast wallet address "$KEY")"
fi
echo "Testnet signer: $ADDR | chain: $CHAIN_ID | USDC: $USDC"

ETH_BAL="$(cast balance "$ADDR" --rpc-url "$RPC")"
USDC_BAL="$(cast call "$USDC" "balanceOf(address)(uint256)" "$ADDR" --rpc-url "$RPC")"
echo "Before: ETH=$ETH_BAL wei, test USDC=$USDC_BAL base units"
if [ "$ETH_BAL" = "0" ] || [ "$USDC_BAL" = "0" ]; then
  echo "Need test ETH and test USDC first: https://faucet.circle.com/ (USDC+ETH) or https://faucets.chain.link/base-sepolia" >&2
  exit 1
fi

# Deploy SICEscrow on Base Sepolia (mainnetEnabled=false)
DEPLOY_OUT="$(cd "$SIC_REPO" && \
  PRIVATE_KEY="$KEY" USDC_ADDRESS="$USDC" \
  FEE_RECIPIENT="$ADDR" ARBITER="$ADDR" \
  BASE_SEPOLIA_RPC_URL="$RPC" \
  forge script script/DeployBaseSepolia.s.sol:DeployBaseSepolia \
    --rpc-url "$RPC" --broadcast --non-interactive 2>&1)"
echo "$DEPLOY_OUT" | grep -E '^(ESCROW|USDC|CHAIN_ID|MAINNET_ENABLED|FEE_BPS)=' || true
ESCROW="$(echo "$DEPLOY_OUT" | sed -n 's/^ESCROW //p' | tail -1 | awk '{print $1}')"
if [ -z "$ESCROW" ]; then
  ESCROW="$(python3 - "$SIC_REPO/broadcast/DeployBaseSepolia.s.sol/84532/run-latest.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
for t in d.get("transactions",[]):
    if t.get("transactionType")=="CREATE" and t.get("contractName")=="SICEscrow":
        print(t["contractAddress"])
PY
)"
fi
: "${ESCROW:?escrow deployment address not found}"
echo "Deployed SICEscrow: $ESCROW"

# Two roles use distinct testnet keys derived from the same funded wallet is not
# possible; generate a fresh worker key and fund it with 0.1 test USDC + test ETH.
WORKER_KEY="$(cast wallet new --json | python3 -c 'import json,sys;print(json.load(sys.stdin)[0]["private_key"])')"
WORKER_ADDR="$(cast wallet address "$WORKER_KEY")"
cast send "$USDC" "transfer(address,uint256)(bool)" "$WORKER_ADDR" 1000000 \
  --private-key "$KEY" --rpc-url "$RPC" >/dev/null
cast send "$WORKER_ADDR" --value 1000000000000000 \
  --private-key "$KEY" --rpc-url "$RPC" >/dev/null
echo "Funded worker: $WORKER_ADDR (1 test USDC + 0.001 test ETH)"

SIC_SEPOLIA_RPC="$RPC" \
SIC_ESCROW_ADDRESS="$ESCROW" \
SIC_USDC_ADDRESS="$USDC" \
SIC_POSTER_KEY="$KEY" \
SIC_WORKER_KEY="$WORKER_KEY" \
SIC_AMOUNT_USDC="1" \
python3 "$ROOT/examples/base_sepolia_roundtrip.py"

echo "After: poster USDC=$(cast call "$USDC" "balanceOf(address)(uint256)" "$ADDR" --rpc-url "$RPC")"
echo "After: worker USDC=$(cast call "$USDC" "balanceOf(address)(uint256)" "$WORKER_ADDR" --rpc-url "$RPC")"
echo "After: escrow USDC=$(cast call "$USDC" "balanceOf(address)(uint256)" "$ESCROW" --rpc-url "$RPC")"
