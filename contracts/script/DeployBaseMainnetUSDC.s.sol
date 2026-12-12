// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Julius Lhamo Landes (Amortia)
pragma solidity ^0.8.26;

import {EscrowBatchSettlement} from "../src/EscrowBatchSettlement.sol";
import {StakeSlashingAdapter} from "../src/StakeSlashingAdapter.sol";

/// @notice Minimal Forge Script Vm interface (zero external forge-std dependency).
interface VmMainnetScript {
    function envOr(string calldata name, address defaultValue) external view returns (address);
    function envOr(string calldata name, uint256 defaultValue) external view returns (uint256);
    function envOr(string calldata name, bool defaultValue) external view returns (bool);
    function startBroadcast(uint256 privateKey) external;
    function startBroadcast() external;
    function stopBroadcast() external;
}

/// @title DeployBaseMainnetUSDC
/// @notice Production-hardened Base Mainnet (`chainId == 8453`) deployment script for Amortia v0.5.0:
///   1. `EscrowBatchSettlement` v2 (ETH + Circle Base USDC, gas-bounded ERC-1271 `50_000` stipend,
///      `settleBatchTokenSafe` fault isolation, `depositTokenFor` sponsored/Paymaster funding).
///   2. `StakeSlashingAdapter` v2 (EIP-712 SLACommitment/DeliveryProof, refundable `challengerBond`).
///
/// Safety guards:
///   - Enforces `block.chainid == 8453` (overrideable only via `ALLOW_NON_MAINNET_DRYRUN=true` for CI).
///   - Verifies canonical Circle Base Mainnet USDC (`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`)
///     has live contract code when running on Base Mainnet.
///   - Never deploys `MockERC8004Registry` on Base Mainnet.
///
/// Dry-run simulation against live Base Mainnet (zero gas spent):
///   forge script script/DeployBaseMainnetUSDC.s.sol --rpc-url https://mainnet.base.org
///
/// Live Base Mainnet broadcast + Basescan verification:
///   DEPLOYER_PRIVATE_KEY=0x... \
///   BASESCAN_API_KEY=... \
///   forge script script/DeployBaseMainnetUSDC.s.sol \
///     --rpc-url https://mainnet.base.org \
///     --broadcast \
///     --verify \
///     --etherscan-api-key "$BASESCAN_API_KEY"
contract DeployBaseMainnetUSDC {
    VmMainnetScript private constant vm =
        VmMainnetScript(address(uint160(uint256(keccak256("hevm cheat code")))));

    /// @notice Canonical Circle Native USDC on Base Mainnet (6 decimals).
    address public constant BASE_MAINNET_USDC = 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913;
    uint256 public constant BASE_MAINNET_CHAIN_ID = 8453;

    event BaseMainnetDeployed(
        uint256 indexed chainId,
        address settlementV2,
        address slaAdapterV2,
        address erc8004Registry,
        address canonicalUsdc,
        uint256 challengerBondWei
    );

    function run()
        external
        returns (
            EscrowBatchSettlement settlement,
            StakeSlashingAdapter slaAdapter
        )
    {
        bool allowNonMainnet = vm.envOr("ALLOW_NON_MAINNET_DRYRUN", false);
        require(
            block.chainid == BASE_MAINNET_CHAIN_ID || allowNonMainnet,
            "DeployBaseMainnetUSDC: wrong chainId (expected Base Mainnet 8453)"
        );
        if (block.chainid == BASE_MAINNET_CHAIN_ID) {
            require(BASE_MAINNET_USDC.code.length > 0, "canonical Base USDC has no code");
        }

        uint256 pk = vm.envOr("DEPLOYER_PRIVATE_KEY", uint256(0));
        address erc8004Registry = vm.envOr("ERC8004_REGISTRY", address(0));
        bool deploySla = vm.envOr("DEPLOY_SLA_ADAPTER", true);

        uint256 minStakeWei = vm.envOr("SLA_MIN_STAKE_WEI", uint256(0.05 ether));
        uint256 challengeWindowSec = vm.envOr("SLA_CHALLENGE_WINDOW_SEC", uint256(3600));
        uint256 slashBps = vm.envOr("SLA_SLASH_BPS", uint256(2000)); // 20%
        uint256 challengerBondWei = vm.envOr("SLA_CHALLENGER_BOND_WEI", uint256(0.0002 ether));

        if (pk != 0) {
            vm.startBroadcast(pk);
        } else {
            vm.startBroadcast();
        }

        settlement = new EscrowBatchSettlement();

        if (deploySla) {
            slaAdapter = new StakeSlashingAdapter(
                minStakeWei,
                challengeWindowSec,
                slashBps,
                -100,
                erc8004Registry,
                challengerBondWei
            );
        }

        vm.stopBroadcast();

        emit BaseMainnetDeployed(
            block.chainid,
            address(settlement),
            address(slaAdapter),
            erc8004Registry,
            BASE_MAINNET_USDC,
            challengerBondWei
        );
    }
}
