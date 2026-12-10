# Security Policy

## Supported Versions

| Version / Branch | Status |
| :--- | :--- |
| `main` (`0.2.x`+) | Actively maintained |
| `v1.0.0-thesis` (`thesis-v1`) | Frozen academic snapshot (security fixes backported only if critical) |

---

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities in smart contracts, EIP-712 voucher verification, W3C DID resolution, or receipt auditing.

Instead, report vulnerabilities privately via **GitHub Security Advisories** (`Security` -> `Advisories` -> `Report a vulnerability` on [JuliusLhamo/a2a-mcp-econ](https://github.com/JuliusLhamo/a2a-mcp-econ/security/advisories/new)).

Please include:
- A clear description of the vulnerability and affected component (`econ_core`, `econ_proxy`, `econ_router`, or `contracts/`).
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
   - In production, configure `ERC8004IdentityResolver` with a live RPC endpoint (`verify_did_owner=True`) and always keep `verify_receipts=True` in `econ_router` so spoofed endpoints or tampered responses fail closed.
4. **Admin Settlement Endpoint:**
   - `POST /admin/settle` on `econ_proxy` should only be exposed on an internal network or protected behind an authenticated gateway/network policy in Kubernetes deployments.
