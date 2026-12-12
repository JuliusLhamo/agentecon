# Amortia Smart-Contract Security Audit Checklist & Base Mainnet Readiness (M1)

**Contracts in Scope (`Solidity 0.8.26`, zero external library dependencies):**
1. [`src/EscrowBatchSettlement.sol`](src/EscrowBatchSettlement.sol) — Hybrid cumulative EIP-712 payment channels & batch settlement for native ETH and ERC-20 stablecoins (Base USDC).
2. [`src/StakeSlashingAdapter.sol`](src/StakeSlashingAdapter.sol) — Provider stake bonding, EIP-712 `SLACommitment` / `DeliveryProof` verification, optimistic slashing, and ERC-8004 penalty reporting.

---

## 1. Core Security Invariants (Verified via 1,000-Run Foundry Fuzzing)

| # | Invariant | Enforced Mechanism | Verified By |
| :-: | :--- | :--- | :--- |
| 1 | **ETH Solvency Conservation** | `address(this).balance == totalLiabilities` after every deposit, batch settle, claim, and withdraw | `testFuzz_SettleBatchSolvencyAndConservation` |
| 2 | **ERC-20 USDC Solvency Conservation** | `IERC20(token).balanceOf(this) == totalTokenLiabilities[token]` using balance-delta `depositToken()` (fee-on-transfer safe) | `testFuzz_SettleBatchTokenSolvencyAndConservation` |
| 3 | **Cross-Token Replay Isolation** | `TokenCumulativeVoucher` commits `v.token` inside EIP-712 typed struct + `tokenChannelKey(client, provider, token, channelId)` | `testTokenVoucherCannotReplayAcrossDifferentToken` |
| 4 | **Cross-Chain / Fork Replay Protection** | `DOMAIN_SEPARATOR()` dynamically hashes `block.chainid` and `address(this)` | `DOMAIN_SEPARATOR()` |
| 5 | **ECDSA Malleability Guard** | Rejects `v ∉ {27, 28}` and enforces `s <= SECP256K1N_HALF` (EIP-2) before `ecrecover` | `_recoverSigner()` |
| 6 | **Pull-Over-Push DoS Immunity** | Zero external calls inside `settleBatch()` and `settleBatchToken()`; reverting provider cannot block multi-provider batch | `testRevertingProviderCannotDoSMultiProviderBatch` |
| 7 | **Monotonic Channel Caps** | `claimedTotal > prevSettled` and `claimedTotal <= v.cumulativeAuthorized` enforced strictly per channel | `testRevertWhenClaimExceedsAuthorized`, `testRevertTokenClaimExceedsAuthorized` |
| 8 | **Zero-Address & Contract-Code Guards** | Rejects `v.provider == address(0)`, `v.token == address(0)`, and non-contract ERC-20 targets (`token.code.length > 0`) | `EscrowBatchSettlement.sol` |
| 9 | **Reentrancy Lock + CEI** | Explicit `nonReentrant` mutex + Checks-Effects-Interactions on all ETH/ERC-20 withdrawals, claims, unstakes, and slashes | `EscrowBatchSettlement.sol`, `StakeSlashingAdapter.sol` |
| 10 | **Anti-Collusion Slashing Split** | 50% burned to `0x...dEaD`, 50% to client (`burnAmt + clientComp == slashAmount`) | `testFuzz_SlashSplitConservation` |
| 11 | **Active-Challenge Unstake Lock** | `activeChallenges[msg.sender] == 0` blocks stake withdrawal while any SLA challenge is open | `StakeSlashingAdapter.sol` |

---

## 2. Internal Pre-Audit Hardening Fixes Applied (v0.1.2 → M1)

1. **`EscrowBatchSettlement.sol`:** Added `require(v.provider != address(0), "zero provider")` in both `settleBatch` and `settleBatchToken` to prevent accidental permanent lockup of settled funds to `address(0)`.
2. **`EscrowBatchSettlement.sol`:** Added `require(token.code.length > 0, "token not contract")` in `_safeTransfer` and `_safeTransferFrom` (matching OpenZeppelin `SafeERC20` best practice).
3. **`StakeSlashingAdapter.sol`:** Added explicit `nonReentrant` mutex to `unstake()` and `finalizeSlash()`, and added `require(amount > 0, "zero unstake")` to prevent zero-value withdrawal events.

### Accepted / Intentional Design Notes (Slither 0.11.6 Verified Clean)
- **`reentrancy-balance` / `reentrancy-benign` on `depositToken` (Verified False Positive):** `depositToken` intentionally measures `balAfter - balBefore` across `_safeTransferFrom` to remain solvent with fee-on-transfer ERC-20s, and is strictly protected by the `nonReentrant` mutex.
- **`incorrect-equality` on `openSLAChallenge` (Verified False Positive):** Compares enum `ChallengeStatus.None` (state-machine guard, not a balance or timestamp comparison).
- **Inline `assembly` in `_recoverSigner`:** Minimal 3-line `mload` extraction of `(r, s, v)` from 65-byte ECDSA signatures, bounded by `sig.length == 65` and EIP-2 `SECP256K1N_HALF`.
- **Low-level `.call` for ETH & ERC-20:** Standard post-Istanbul ETH forwarding (protected by `nonReentrant` + CEI) and SafeERC20 optional-bool decoding (compatible with both Circle Base USDC and non-returning tokens).
- **`block.timestamp` comparison:** Used solely for voucher expiry and multi-minute/hour optimistic SLA challenge windows (tolerance vastly exceeds L2 sequencer timestamp drift).

---

## 3. Continuous Automated Security CI

Every change under `contracts/` triggers [`.github/workflows/security.yml`](../.github/workflows/security.yml):
1. `forge test -vv --fuzz-runs 1000 --gas-report`
2. `forge script script/DeployBase.s.sol` dry-run simulation
3. `slither . --fail-medium` static analysis with uploaded Markdown report artifact (`slither-security-report`).

---

## 4. Base Mainnet (`chainId: 8453`) Deployment & Verification Runbook

> **Pre-Mainnet Gate:** Complete an independent third-party audit (e.g., Base Grant M1 security review) before custodying material user USDC on Base Mainnet.

### Canonical Circle Base L2 USDC Addresses
- **Base Mainnet (`8453`):** `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`
- **Base Sepolia (`84532`):** `0x036CbD53842c5426634e7929541eC2318f3dCF7e`

### 1. Dry-Run Simulation Against Live Base Mainnet (Zero Gas)
```bash
cd contracts
forge script script/DeployBase.s.sol --rpc-url https://mainnet.base.org
```

### 2. Broadcast & Auto-Verify on Basescan (Base Mainnet)
```bash
cd contracts
DEPLOYER_PRIVATE_KEY="0x<HARDWARE_OR_DEDICATED_DEPLOYER_KEY>" \
ERC8004_REGISTRY="0x<MAINNET_ERC8004_REGISTRY_OR_ZERO>" \
DEPLOY_MOCK_REGISTRY="false" \
BASESCAN_API_KEY="<YOUR_BASESCAN_KEY>" \
forge script script/DeployBase.s.sol \
  --rpc-url https://mainnet.base.org \
  --broadcast \
  --verify \
  --etherscan-api-key "$BASESCAN_API_KEY"
```

### 3. Post-Deployment Smoke Checks
1. Verify contract source matches on `https://basescan.org/address/<SETTLEMENT_ADDRESS>#code`.
2. Update `NETWORK_PRESETS["base-mainnet"]["settlement_contract"]` in `packages/amortia/proxy/cli.py`.
3. Execute a `1.00 USDC` live cycle (`approve` → `depositToken` → `settleBatchToken` → `claimAllTokenRevenue` → `withdrawToken`) and verify `totalTokenLiabilities(USDC) == IERC20(USDC).balanceOf(settlement)`.
4. Register the verified Base Mainnet deployer address on **Optimism OP Atlas** (`https://atlas.optimism.io/missions`).
