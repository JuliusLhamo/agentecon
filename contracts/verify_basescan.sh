#!/usr/bin/env bash
# Verify all three deployed Base Sepolia (chainId 84532) contracts on Basescan.
# Usage:
#   BASESCAN_API_KEY="<YOUR_ETHERSCAN_V2_OR_BASESCAN_API_KEY>" bash contracts/verify_basescan.sh
set -euo pipefail

if [[ -z "${BASESCAN_API_KEY:-}" ]]; then
  echo "Error: set BASESCAN_API_KEY env var (Etherscan V2 API key works for Base Sepolia)." >&2
  exit 1
fi

FORGE_BIN="${HOME}/.foundry/bin/forge"
CAST_BIN="${HOME}/.foundry/bin/cast"
if ! command -v "$FORGE_BIN" >/dev/null 2>&1; then
  FORGE_BIN="forge"
  CAST_BIN="cast"
fi

REGISTRY_ADDR="0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca"
ESCROW_ADDR="0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
SLASHING_ADDR="0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15"

cd "$(dirname "$0")"

echo "[1/3] Verifying MockERC8004Registry (${REGISTRY_ADDR})..."
"$FORGE_BIN" verify-contract \
  --chain-id 84532 \
  --compiler-version v0.8.26 \
  --num-of-optimizations 200 \
  --etherscan-api-key "$BASESCAN_API_KEY" \
  --watch \
  "$REGISTRY_ADDR" \
  src/MockERC8004Registry.sol:MockERC8004Registry

echo "[2/3] Verifying EscrowBatchSettlement (${ESCROW_ADDR})..."
"$FORGE_BIN" verify-contract \
  --chain-id 84532 \
  --compiler-version v0.8.26 \
  --num-of-optimizations 200 \
  --etherscan-api-key "$BASESCAN_API_KEY" \
  --watch \
  "$ESCROW_ADDR" \
  src/EscrowBatchSettlement.sol:EscrowBatchSettlement

echo "[3/3] Verifying StakeSlashingAdapter (${SLASHING_ADDR})..."
CONSTRUCTOR_ARGS=$("$CAST_BIN" abi-encode \
  "constructor(uint256,uint256,uint256,int256,address)" \
  10000000000000 15 2000 -100 "$REGISTRY_ADDR")

"$FORGE_BIN" verify-contract \
  --chain-id 84532 \
  --compiler-version v0.8.26 \
  --num-of-optimizations 200 \
  --constructor-args "$CONSTRUCTOR_ARGS" \
  --etherscan-api-key "$BASESCAN_API_KEY" \
  --watch \
  "$SLASHING_ADDR" \
  src/StakeSlashingAdapter.sol:StakeSlashingAdapter

echo "All 3 contracts verified on https://sepolia.basescan.org !"
