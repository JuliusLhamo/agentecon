// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Julius Lhamo Landes (Amortia)
pragma solidity ^0.8.26;

import {EscrowBatchSettlement} from "../src/EscrowBatchSettlement.sol";
import {MockERC8004Registry} from "../src/MockERC8004Registry.sol";
import {StakeSlashingAdapter} from "../src/StakeSlashingAdapter.sol";

/// @notice Minimal Forge Script Vm interface (zero external forge-std dependency).
interface VmScript {
    function envUint(string calldata name) external view returns (uint256);
    function envOr(string calldata name, address defaultValue) external view returns (address);
    function envOr(string calldata name, uint256 defaultValue) external view returns (uint256);
    function envOr(string calldata name, bool defaultValue) external view returns (bool);
    function startBroadcast(uint256 privateKey) external;
    function startBroadcast() external;
    function stopBroadcast() external;
}

/// @title DeployBase
/// @notice Deterministic Foundry deployment script for Base Mainnet (8453), Base Sepolia (84532),
/// and local Anvil (31337).
///
/// Usage (Dry-Run Simulation — zero gas spent):
///   forge script script/DeployBase.s.sol --rpc-url https://mainnet.base.org
///
/// Usage (Live Base Mainnet Broadcast + Basescan Verification):
///   DEPLOYER_PRIVATE_KEY=0x... \
///   BASESCAN_API_KEY=... \
///   forge script script/DeployBase.s.sol \
///     --rpc-url https://mainnet.base.org \
///     --broadcast \
///     --verify \
///     --etherscan-api-key "$BASESCAN_API_KEY"
contract DeployBase {
    VmScript private constant vm = VmScript(address(uint160(uint256(keccak256("hevm cheat code")))));

    // Canonical Circle USDC addresses on Base L2
    address public constant BASE_MAINNET_USDC = 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913;
    address public constant BASE_SEPOLIA_USDC = 0x036CbD53842c5426634e7929541eC2318f3dCF7e;

    event Deployed(
        uint256 indexed chainId,
        address settlement,
        address slaAdapter,
        address erc8004Registry,
        address canonicalUsdc
    );

    function run()
        external
        returns (
            EscrowBatchSettlement settlement,
            StakeSlashingAdapter slaAdapter,
            address erc8004Registry
        )
    {
        uint256 pk = vm.envOr("DEPLOYER_PRIVATE_KEY", uint256(0));
        address configuredRegistry = vm.envOr("ERC8004_REGISTRY", address(0));
        bool deploySla = vm.envOr("DEPLOY_SLA_ADAPTER", true);
        bool deployMockRegistry = vm.envOr("DEPLOY_MOCK_REGISTRY", block.chainid != 8453);

        uint256 minStakeWei = vm.envOr("SLA_MIN_STAKE_WEI", uint256(0.05 ether));
        uint256 challengeWindowSec = vm.envOr("SLA_CHALLENGE_WINDOW_SEC", uint256(3600));
        uint256 slashBps = vm.envOr("SLA_SLASH_BPS", uint256(2000)); // 20%
        // Anti-griefing challenger bond: 0.0002 ETH (~$0.60) default on Base Mainnet (TN-07), 0 on testnet/local
        uint256 defaultBondWei = block.chainid == 8453 ? uint256(0.0002 ether) : uint256(0);
        uint256 challengerBondWei = vm.envOr("SLA_CHALLENGER_BOND_WEI", defaultBondWei);

        if (pk != 0) {
            vm.startBroadcast(pk);
        } else {
            vm.startBroadcast();
        }

        // 1. Deploy core ETH + ERC-20 USDC cumulative batch settlement contract (v2 ERC-1271 + Safe batch)
        settlement = new EscrowBatchSettlement();

        // 2. Wire ERC-8004 registry (existing mainnet registry, or deploy mock on testnet/anvil)
        erc8004Registry = configuredRegistry;
        if (erc8004Registry == address(0) && deployMockRegistry) {
            MockERC8004Registry mockReg = new MockERC8004Registry();
            erc8004Registry = address(mockReg);
        }

        // 3. Optionally deploy SLA slashing adapter (v2 refundable challengerBond)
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

        address usdc = block.chainid == 8453
            ? BASE_MAINNET_USDC
            : (block.chainid == 84532 ? BASE_SEPOLIA_USDC : address(0));

        emit Deployed(
            block.chainid,
            address(settlement),
            address(slaAdapter),
            erc8004Registry,
            usdc
        );
    }
}
