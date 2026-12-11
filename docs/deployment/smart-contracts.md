# Smart Contracts & Base L2 Deployment

Amortia's settlement and SLA accountability contracts are written in **Solidity `0.8.26`** with zero external runtime dependencies, verified by **Slither 0.11.6** (`--fail-medium`) and **1,000-run Foundry fuzz tests** in CI (`.github/workflows/security.yml`).

---

## 1. Contract Suite (`contracts/src/`)

| Contract | Purpose | Key Security Invariants |
| :--- | :--- | :--- |
| **`EscrowBatchSettlement.sol`** | Cumulative EIP-712 batch settlement for both **native ETH** and **ERC-20 tokens (Base USDC)** | Pull-Over-Push provider crediting (zero external transfers inside batch loops); strict CEI + `nonReentrant`; low-`s` `ecrecover` malleability guard (`SECP256K1N_HALF`); `v.provider != address(0)`; `token.code.length > 0`; balance-delta fee-on-transfer-safe `depositToken`; conservation invariant `balance >= totalLiabilities`. |
| **`StakeSlashingAdapter.sol`** | Provider bonding, deterministic `SchemaMismatch` / `OutputMismatch` SLA challenges, and ERC-8004 reputation feedback | `nonReentrant` on `unstake` and `finalizeSlash`; `amount > 0` check on `unstake`; configurable `minStakeWei`, `challengeWindowSec`, and `slashBps`. |
| **`MockERC8004Registry.sol`** | Lightweight ERC-8004 agent identity & reputation registry for Base Sepolia and local Anvil testing | Maps `agentId -> (owner, agentCardUri, reputationScore, feedbackCount)`. |

---

## 2. Canonical Addresses

### Base Sepolia (`chainId 84532`) — Pre-Deployed & Verified

| Contract | Address |
| :--- | :--- |
| `EscrowBatchSettlement` | `0x82120fFb9F3e073Cc34e7829E2a59295313D9417` |
| `StakeSlashingAdapter` | `0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15` |
| `MockERC8004Registry` | `0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca` |
| Circle USDC (Base Sepolia) | `0x036CbD53842c5426634e7929541eC2318f3dCF7e` |

### Base Mainnet (`chainId 8453`)

| Asset | Address |
| :--- | :--- |
| Canonical Circle USDC (Base Mainnet) | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` |

---

## 3. Deploying with Foundry (`DeployBase.s.sol`)

`contracts/script/DeployBase.s.sol` deploys `EscrowBatchSettlement`, optionally wires an existing `ERC8004_REGISTRY` (or deploys `MockERC8004Registry` on testnet/Anvil), and optionally deploys `StakeSlashingAdapter`.

### Dry-Run Simulation Against Base Mainnet (Zero Gas Spent)

```bash
cd contracts
forge script script/DeployBase.s.sol --rpc-url https://mainnet.base.org
```

### Live Broadcast & Basescan Verification

```bash
cd contracts
DEPLOYER_PRIVATE_KEY="0x<HARDWARE_OR_DEPLOYER_KEY>" \
BASESCAN_API_KEY="<YOUR_BASESCAN_KEY>" \
ERC8004_REGISTRY="0x<MAINNET_ERC8004_REGISTRY>" \
forge script script/DeployBase.s.sol \
  --rpc-url https://mainnet.base.org \
  --broadcast \
  --verify \
  --etherscan-api-key "$BASESCAN_API_KEY"
```

### Optional Deployment Script Environment Variables

| Env Var | Default | Description |
| :--- | :--- | :--- |
| `DEPLOYER_PRIVATE_KEY` | *(forge `--private-key` / Ledger)* | Broadcast signer key |
| `ERC8004_REGISTRY` | `address(0)` | Existing ERC-8004 registry address to wire into `StakeSlashingAdapter` |
| `DEPLOY_SLA_ADAPTER` | `true` | Whether to deploy `StakeSlashingAdapter` |
| `DEPLOY_MOCK_REGISTRY` | `true` (except `chainId == 8453`) | Deploy `MockERC8004Registry` if `ERC8004_REGISTRY` is unset |
| `SLA_MIN_STAKE_WEI` | `0.05 ether` | Minimum provider stake bond |
| `SLA_CHALLENGE_WINDOW_SEC` | `3600` | Dispute challenge window in seconds |
| `SLA_SLASH_BPS` | `2000` (20%) | Slash percentage in basis points |

---

## 4. Running Security & Fuzz Tests Locally

```bash
cd contracts
forge test -vv --fuzz-runs 1000
```

See `contracts/SECURITY_AUDIT_CHECKLIST.md` for the full static analysis, Slither triage, and invariant verification log.
