# Security Policy

## Supported Versions

| Version / Branch | Status |
| :--- | :--- |
| `main` (`0.1.x`+) | Actively maintained |

---

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities in smart contracts, EIP-712 voucher verification, W3C DID resolution, or receipt auditing.

Instead, report vulnerabilities privately via **GitHub Security Advisories** (`Security` -> `Advisories` -> `Report a vulnerability` on [amortia/amortia](https://github.com/amortia/amortia/security/advisories/new)) or email `julius.landes@amortia.cloud`.

Please include:
- A clear description of the vulnerability and affected component (`amortia.core`, `amortia.proxy`, `amortia.router`, or `contracts/`).
- Minimal reproduction steps or a Foundry / `pytest` PoC.
- Potential impact (e.g., voucher replay, escrow insolvency, DID spoofing, DoS).

You will receive an initial acknowledgment within **72 hours**.

---

## Security Architecture & Production Caveats

1. **Smart-Contract Solvency & Reentrancy:**
   - `EscrowBatchSettlement.sol` enforces EIP-712 domain separation (`chainId` + `verifyingContract`), monotonic cumulative channel caps, and **Pull-Over-Push** revenue claims (`claimAllRevenue`) so a reverting recipient cannot DoS a multi-provider batch.
   - `StakeSlashingAdapter.sol` enforces a `50%` burn to `0x...dEaD` to deter collusive self-slashing.
   - **Audit Notice:** The contracts are verified on Base Sepolia (`chainId 84532`) and tested with 256-run Foundry fuzz invariants, but have **not yet undergone an external commercial smart-contract audit**. Do not custody material mainnet funds without an independent audit.
2. **Private Keys & Testnet Defaults:**
   - Example manifests (`examples/`, `deploy/`) use deterministic Anvil/Foundry test keys (`0xac09...` / `0x59c6...`) strictly for local/testnet demos. **Never reuse demo keys on mainnet or fund them with real assets.**
3. **DID & Receipt Enforcement:**
   - In production, configure `ERC8004IdentityResolver` with a live RPC endpoint (`verify_did_owner=True`) and always keep `verify_receipts=True` in `amortia.router` so spoofed endpoints or tampered responses fail closed.
4. **Admin Settlement Endpoint:**
   - `POST /admin/settle` on `amortia-proxy` should only be exposed on an internal network or protected behind an authenticated gateway/network policy in Kubernetes deployments.
