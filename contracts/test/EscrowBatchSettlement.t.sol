// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {EscrowBatchSettlement} from "../src/EscrowBatchSettlement.sol";
import {MockUSDC} from "../src/MockUSDC.sol";

interface Vm {
    function addr(uint256 privateKey) external returns (address);
    function sign(uint256 privateKey, bytes32 digest) external returns (uint8 v, bytes32 r, bytes32 s);
    function deal(address who, uint256 newBalance) external;
    function prank(address msgSender) external;
    function warp(uint256 newTimestamp) external;
    function expectRevert(bytes calldata revertData) external;
}

/// @dev Malicious contract that rejects incoming ETH transfers to test Pull-Over-Push DoS safety.
contract RevertingProvider {
    receive() external payable {
        revert("refuse ETH");
    }
}

/// @dev Minimal 1-of-1 ERC-1271 smart wallet (e.g., Coinbase Smart Wallet / single-owner AA).
contract MockERC1271SingleWallet {
    address public immutable owner;

    constructor(address _owner) {
        owner = _owner;
    }

    function isValidSignature(bytes32 hash, bytes calldata sig) external view returns (bytes4) {
        if (sig.length != 65) return 0xffffffff;
        bytes32 r = bytes32(sig[0:32]);
        bytes32 s = bytes32(sig[32:64]);
        uint8 v = uint8(sig[64]);
        if (v < 27) v += 27;
        return ecrecover(hash, v, r, s) == owner ? bytes4(0x1626ba7e) : bytes4(0xffffffff);
    }
}

/// @dev Minimal 2-of-3 Safe-style ERC-1271 multisig smart wallet (sorted unique signers).
contract MockERC1271Safe2of3 {
    mapping(address => bool) public isOwner;

    constructor(address o1, address o2, address o3) {
        isOwner[o1] = true;
        isOwner[o2] = true;
        isOwner[o3] = true;
    }

    function isValidSignature(bytes32 hash, bytes calldata sig) external view returns (bytes4) {
        if (sig.length != 130) return 0xffffffff;
        address s1 = _recover(hash, sig[0:65]);
        address s2 = _recover(hash, sig[65:130]);
        if (s1 == address(0) || s2 == address(0) || s1 == s2) return 0xffffffff;
        return (isOwner[s1] && isOwner[s2]) ? bytes4(0x1626ba7e) : bytes4(0xffffffff);
    }

    function _recover(bytes32 hash, bytes calldata sig) internal pure returns (address) {
        bytes32 r = bytes32(sig[0:32]);
        bytes32 s = bytes32(sig[32:64]);
        uint8 v = uint8(sig[64]);
        if (v < 27) v += 27;
        return ecrecover(hash, v, r, s);
    }
}

/// @dev Adversarial ERC-1271 wallet that burns all forwarded gas in an infinite loop.
contract GasBombSmartWallet {
    function isValidSignature(bytes32, bytes calldata) external pure returns (bytes4) {
        uint256 acc = 1;
        while (true) {
            acc = uint256(keccak256(abi.encode(acc)));
        }
        return acc == 0 ? bytes4(0x1626ba7e) : bytes4(0xffffffff);
    }
}

contract EscrowBatchSettlementTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    EscrowBatchSettlement private escrow;
    MockUSDC private usdc;
    MockUSDC private otherToken;
    uint256 private client1Pk = 0xA11CE;
    uint256 private client2Pk = 0xB0B;
    address private client1;
    address private client2;
    address private provider = address(0xCAFE);

    function setUp() public {
        escrow = new EscrowBatchSettlement();
        usdc = new MockUSDC();
        otherToken = new MockUSDC();
        client1 = vm.addr(client1Pk);
        client2 = vm.addr(client2Pk);
        vm.deal(client1, 100 ether);
        vm.deal(client2, 100 ether);

        vm.prank(client1);
        escrow.deposit{value: 2 ether}();
        vm.prank(client2);
        escrow.deposit{value: 2 ether}();

        // Fund clients with 1,000 mUSDC (6 decimals) and deposit 500 mUSDC each into escrow
        usdc.mint(client1, 1_000_000_000);
        usdc.mint(client2, 1_000_000_000);
        vm.prank(client1);
        usdc.approve(address(escrow), type(uint256).max);
        vm.prank(client1);
        escrow.depositToken(address(usdc), 500_000_000);

        vm.prank(client2);
        usdc.approve(address(escrow), type(uint256).max);
        vm.prank(client2);
        escrow.depositToken(address(usdc), 500_000_000);
    }

    function _signVoucher(
        uint256 pk,
        EscrowBatchSettlement.CumulativeVoucher memory v
    ) internal returns (bytes memory) {
        bytes32 digest = escrow.voucherDigest(v);
        (uint8 vByte, bytes32 r, bytes32 s) = vm.sign(pk, digest);
        return abi.encodePacked(r, s, vByte);
    }

    function _signTokenVoucher(
        uint256 pk,
        EscrowBatchSettlement.TokenCumulativeVoucher memory v
    ) internal returns (bytes memory) {
        bytes32 digest = escrow.tokenVoucherDigest(v);
        (uint8 vByte, bytes32 r, bytes32 s) = vm.sign(pk, digest);
        return abi.encodePacked(r, s, vByte);
    }

    function testSettleBatchPullOverPushAndIncremental() public {
        EscrowBatchSettlement.CumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.CumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: client1,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.5 ether,
            maxCallCost: 0.1 ether,
            nonce: 5,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 0.35 ether;
        sigs[0] = _signVoucher(client1Pk, vouchers[0]);

        vouchers[1] = EscrowBatchSettlement.CumulativeVoucher({
            client: client2,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.4 ether,
            maxCallCost: 0.1 ether,
            nonce: 3,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = 0.25 ether;
        sigs[1] = _signVoucher(client2Pk, vouchers[1]);

        uint256 settled = escrow.settleBatch(vouchers, actuals, sigs);
        require(settled == 0.60 ether, "wrong settled total");
        require(escrow.providerBalance(provider) == 0.60 ether, "wrong provider credit");
        require(escrow.escrowBalance(client1) == 1.65 ether, "wrong client1 escrow");
        require(escrow.escrowBalance(client2) == 1.75 ether, "wrong client2 escrow");
        require(address(escrow).balance == escrow.totalLiabilities(), "solvency broken");

        // Provider pulls revenue cleanly
        vm.prank(provider);
        uint256 claimed = escrow.claimAllRevenue();
        require(claimed == 0.60 ether, "wrong claimed amount");
        require(provider.balance == 0.60 ether, "wrong provider ETH balance");
        require(escrow.providerBalance(provider) == 0, "provider balance not zeroed");
        require(address(escrow).balance == escrow.totalLiabilities(), "solvency broken after claim");

        // Incremental second settlement on client1 channel pays only delta
        EscrowBatchSettlement.CumulativeVoucher[] memory v2 =
            new EscrowBatchSettlement.CumulativeVoucher[](1);
        uint256[] memory a2 = new uint256[](1);
        bytes[] memory s2 = new bytes[](1);
        v2[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: client1,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.8 ether,
            maxCallCost: 0.1 ether,
            nonce: 9,
            expiry: uint64(block.timestamp + 3600)
        });
        a2[0] = 0.70 ether;
        s2[0] = _signVoucher(client1Pk, v2[0]);

        uint256 delta2 = escrow.settleBatch(v2, a2, s2);
        require(delta2 == 0.35 ether, "wrong incremental delta");
        require(escrow.providerBalance(provider) == 0.35 ether, "wrong updated credit");
    }

    function testRevertingProviderCannotDoSMultiProviderBatch() public {
        RevertingProvider griefProvider = new RevertingProvider();
        EscrowBatchSettlement.CumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.CumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: client1,
            provider: address(griefProvider),
            channelId: 1,
            cumulativeAuthorized: 0.2 ether,
            maxCallCost: 0.1 ether,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 0.15 ether;
        sigs[0] = _signVoucher(client1Pk, vouchers[0]);

        vouchers[1] = EscrowBatchSettlement.CumulativeVoucher({
            client: client2,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.2 ether,
            maxCallCost: 0.1 ether,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = 0.10 ether;
        sigs[1] = _signVoucher(client2Pk, vouchers[1]);

        // Pull-over-push guarantees RevertingProvider cannot brick the batch!
        uint256 total = escrow.settleBatch(vouchers, actuals, sigs);
        require(total == 0.25 ether, "batch should succeed despite reverting provider");

        vm.prank(provider);
        escrow.claimAllRevenue();
        require(provider.balance == 0.10 ether, "honest provider claim failed");
    }

    function testFuzz_SettleBatchSolvencyAndConservation(
        uint64 rawClaim1,
        uint64 rawClaim2
    ) public {
        // Bound claims to [1 wei, 1 ether] within the 2 ether escrow deposits
        uint256 c1 = (uint256(rawClaim1) % 1 ether) + 1;
        uint256 c2 = (uint256(rawClaim2) % 1 ether) + 1;

        EscrowBatchSettlement.CumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.CumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: client1,
            provider: provider,
            channelId: 7,
            cumulativeAuthorized: c1 + 100,
            maxCallCost: c1,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = c1;
        sigs[0] = _signVoucher(client1Pk, vouchers[0]);

        vouchers[1] = EscrowBatchSettlement.CumulativeVoucher({
            client: client2,
            provider: provider,
            channelId: 7,
            cumulativeAuthorized: c2 + 100,
            maxCallCost: c2,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = c2;
        sigs[1] = _signVoucher(client2Pk, vouchers[1]);

        escrow.settleBatch(vouchers, actuals, sigs);

        // Exact conservation & solvency invariant
        uint256 sumBalances = escrow.escrowBalance(client1) +
            escrow.escrowBalance(client2) +
            escrow.providerBalance(provider);
        require(sumBalances == 4 ether, "conservation violated");
        require(address(escrow).balance == escrow.totalLiabilities(), "solvency violated");

        // Claim and withdraw preserve solvency
        vm.prank(provider);
        escrow.claimAllRevenue();
        uint256 rem1 = escrow.escrowBalance(client1);
        vm.prank(client1);
        escrow.withdraw(rem1);
        require(
            address(escrow).balance == escrow.totalLiabilities() &&
                escrow.totalLiabilities() == escrow.escrowBalance(client2),
            "post-withdraw solvency violated"
        );
    }

    function testRevertWhenClaimExceedsAuthorized() public {
        EscrowBatchSettlement.CumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.CumulativeVoucher[](1);
        uint256[] memory actuals = new uint256[](1);
        bytes[] memory sigs = new bytes[](1);

        vouchers[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: client1,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.1 ether,
            maxCallCost: 0.05 ether,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 0.2 ether;
        sigs[0] = _signVoucher(client1Pk, vouchers[0]);

        vm.expectRevert("exceeds authorized");
        escrow.settleBatch(vouchers, actuals, sigs);
    }

    function testRevertWhenExpired() public {
        vm.warp(1000);
        EscrowBatchSettlement.CumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.CumulativeVoucher[](1);
        uint256[] memory actuals = new uint256[](1);
        bytes[] memory sigs = new bytes[](1);

        vouchers[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: client1,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.1 ether,
            maxCallCost: 0.05 ether,
            nonce: 1,
            expiry: 999
        });
        actuals[0] = 0.05 ether;
        sigs[0] = _signVoucher(client1Pk, vouchers[0]);

        vm.expectRevert("voucher expired");
        escrow.settleBatch(vouchers, actuals, sigs);
    }

    // =========================================================================
    // ERC-20 (USDC) MULTI-CLIENT BATCH SETTLEMENT TESTS
    // =========================================================================

    function testSettleBatchTokenUSDCAndPullOverPush() public {
        EscrowBatchSettlement.TokenCumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client1,
            provider: provider,
            token: address(usdc),
            channelId: 1,
            cumulativeAuthorized: 200_000_000, // 200 USDC
            maxCallCost: 10_000_000,
            nonce: 12,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 125_000_000; // 125 USDC
        sigs[0] = _signTokenVoucher(client1Pk, vouchers[0]);

        vouchers[1] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client2,
            provider: provider,
            token: address(usdc),
            channelId: 1,
            cumulativeAuthorized: 150_000_000,
            maxCallCost: 10_000_000,
            nonce: 7,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = 75_000_000; // 75 USDC
        sigs[1] = _signTokenVoucher(client2Pk, vouchers[1]);

        uint256 settled = escrow.settleBatchToken(vouchers, actuals, sigs);
        require(settled == 200_000_000, "wrong USDC settled total");
        require(escrow.tokenProviderBalance(address(usdc), provider) == 200_000_000, "wrong provider USDC credit");
        require(escrow.tokenEscrowBalance(address(usdc), client1) == 375_000_000, "wrong client1 USDC escrow");
        require(escrow.tokenEscrowBalance(address(usdc), client2) == 425_000_000, "wrong client2 USDC escrow");
        require(
            usdc.balanceOf(address(escrow)) == escrow.totalTokenLiabilities(address(usdc)),
            "USDC solvency broken"
        );

        // O(1) Pull-Over-Push USDC withdrawal
        vm.prank(provider);
        uint256 claimed = escrow.claimAllTokenRevenue(address(usdc));
        require(claimed == 200_000_000, "wrong USDC claimed");
        require(usdc.balanceOf(provider) == 200_000_000, "provider did not receive USDC");
        require(escrow.tokenProviderBalance(address(usdc), provider) == 0, "provider credit not zeroed");
        require(
            usdc.balanceOf(address(escrow)) == escrow.totalTokenLiabilities(address(usdc)),
            "USDC solvency broken after claim"
        );

        // Incremental second USDC settlement pays only the delta (50 USDC)
        EscrowBatchSettlement.TokenCumulativeVoucher[] memory v2 =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](1);
        uint256[] memory a2 = new uint256[](1);
        bytes[] memory s2 = new bytes[](1);
        v2[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client1,
            provider: provider,
            token: address(usdc),
            channelId: 1,
            cumulativeAuthorized: 250_000_000,
            maxCallCost: 10_000_000,
            nonce: 20,
            expiry: uint64(block.timestamp + 3600)
        });
        a2[0] = 175_000_000;
        s2[0] = _signTokenVoucher(client1Pk, v2[0]);

        uint256 delta2 = escrow.settleBatchToken(v2, a2, s2);
        require(delta2 == 50_000_000, "wrong incremental USDC delta");
    }

    function testTokenVoucherCannotReplayAcrossDifferentToken() public {
        otherToken.mint(client1, 500_000_000);
        vm.prank(client1);
        otherToken.approve(address(escrow), type(uint256).max);
        vm.prank(client1);
        escrow.depositToken(address(otherToken), 500_000_000);

        // Client signs a voucher strictly for `usdc`
        EscrowBatchSettlement.TokenCumulativeVoucher memory signedForUsdc =
            EscrowBatchSettlement.TokenCumulativeVoucher({
                client: client1,
                provider: provider,
                token: address(usdc),
                channelId: 1,
                cumulativeAuthorized: 100_000_000,
                maxCallCost: 10_000_000,
                nonce: 1,
                expiry: uint64(block.timestamp + 3600)
            });
        bytes memory sig = _signTokenVoucher(client1Pk, signedForUsdc);

        // Attacker swaps `token` field to `otherToken` while keeping the same signature
        EscrowBatchSettlement.TokenCumulativeVoucher[] memory tampered =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](1);
        uint256[] memory actuals = new uint256[](1);
        bytes[] memory sigs = new bytes[](1);
        tampered[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client1,
            provider: provider,
            token: address(otherToken),
            channelId: 1,
            cumulativeAuthorized: 100_000_000,
            maxCallCost: 10_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 50_000_000;
        sigs[0] = sig;

        vm.expectRevert("invalid signature");
        escrow.settleBatchToken(tampered, actuals, sigs);
    }

    function testRevertTokenClaimExceedsAuthorized() public {
        EscrowBatchSettlement.TokenCumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](1);
        uint256[] memory actuals = new uint256[](1);
        bytes[] memory sigs = new bytes[](1);

        vouchers[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client1,
            provider: provider,
            token: address(usdc),
            channelId: 2,
            cumulativeAuthorized: 20_000_000,
            maxCallCost: 5_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 25_000_000;
        sigs[0] = _signTokenVoucher(client1Pk, vouchers[0]);

        vm.expectRevert("exceeds authorized");
        escrow.settleBatchToken(vouchers, actuals, sigs);
    }

    function testRevertTokenDepositZeroOrZeroAddress() public {
        vm.prank(client1);
        vm.expectRevert("zero token");
        escrow.depositToken(address(0), 100);

        vm.prank(client1);
        vm.expectRevert("zero deposit");
        escrow.depositToken(address(usdc), 0);
    }

    function testFuzz_SettleBatchTokenSolvencyAndConservation(
        uint64 rawClaim1,
        uint64 rawClaim2
    ) public {
        // Bound claims to [1, 400 USDC] within the 500 USDC per-client escrow deposits
        uint256 c1 = (uint256(rawClaim1) % 400_000_000) + 1;
        uint256 c2 = (uint256(rawClaim2) % 400_000_000) + 1;

        EscrowBatchSettlement.TokenCumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client1,
            provider: provider,
            token: address(usdc),
            channelId: 99,
            cumulativeAuthorized: c1 + 1000,
            maxCallCost: c1,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = c1;
        sigs[0] = _signTokenVoucher(client1Pk, vouchers[0]);

        vouchers[1] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client2,
            provider: provider,
            token: address(usdc),
            channelId: 99,
            cumulativeAuthorized: c2 + 1000,
            maxCallCost: c2,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = c2;
        sigs[1] = _signTokenVoucher(client2Pk, vouchers[1]);

        escrow.settleBatchToken(vouchers, actuals, sigs);

        // Exact ERC-20 conservation & solvency invariant
        uint256 sumBalances = escrow.tokenEscrowBalance(address(usdc), client1) +
            escrow.tokenEscrowBalance(address(usdc), client2) +
            escrow.tokenProviderBalance(address(usdc), provider);
        require(sumBalances == 1_000_000_000, "USDC conservation violated");
        require(
            usdc.balanceOf(address(escrow)) == escrow.totalTokenLiabilities(address(usdc)),
            "USDC solvency violated"
        );

        // Pull revenue & withdraw remaining client1 escrow, re-checking exact solvency
        vm.prank(provider);
        escrow.claimAllTokenRevenue(address(usdc));
        uint256 rem1 = escrow.tokenEscrowBalance(address(usdc), client1);
        vm.prank(client1);
        escrow.withdrawToken(address(usdc), rem1);

        require(
            usdc.balanceOf(address(escrow)) == escrow.totalTokenLiabilities(address(usdc)) &&
                escrow.totalTokenLiabilities(address(usdc)) ==
                escrow.tokenEscrowBalance(address(usdc), client2),
            "post-withdraw USDC solvency violated"
        );
    }

    // =========================================================================
    // v0.5.0 ERC-1271 SMART WALLET & FAULT-ISOLATED SAFE BATCH TESTS
    // =========================================================================

    function testERC1271SmartWalletAndSafe2of3Settlement() public {
        uint256 owner1Pk = 0x1111;
        uint256 owner2Pk = 0x2222;
        uint256 owner3Pk = 0x3333;
        MockERC1271SingleWallet singleWallet = new MockERC1271SingleWallet(vm.addr(owner1Pk));
        MockERC1271Safe2of3 safeWallet = new MockERC1271Safe2of3(
            vm.addr(owner1Pk),
            vm.addr(owner2Pk),
            vm.addr(owner3Pk)
        );

        // Sponsored funding via depositTokenFor (Paymaster / treasury pattern)
        usdc.mint(client1, 200_000_000);
        vm.prank(client1);
        escrow.depositTokenFor(address(usdc), address(singleWallet), 100_000_000);
        vm.prank(client1);
        escrow.depositTokenFor(address(usdc), address(safeWallet), 100_000_000);

        EscrowBatchSettlement.TokenCumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: address(singleWallet),
            provider: provider,
            token: address(usdc),
            channelId: 1,
            cumulativeAuthorized: 50_000_000,
            maxCallCost: 5_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 30_000_000;
        sigs[0] = _signTokenVoucher(owner1Pk, vouchers[0]);

        vouchers[1] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: address(safeWallet),
            provider: provider,
            token: address(usdc),
            channelId: 1,
            cumulativeAuthorized: 80_000_000,
            maxCallCost: 5_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = 45_000_000;
        {
            bytes32 dSafe = escrow.tokenVoucherDigest(vouchers[1]);
            (uint8 vA, bytes32 rA, bytes32 sA) = vm.sign(owner1Pk, dSafe);
            (uint8 vB, bytes32 rB, bytes32 sB) = vm.sign(owner3Pk, dSafe);
            sigs[1] = abi.encodePacked(rA, sA, vA, rB, sB, vB);
        }

        uint256 settled = escrow.settleBatchToken(vouchers, actuals, sigs);
        require(settled == 75_000_000, "ERC-1271 USDC batch total mismatch");
        require(escrow.tokenProviderBalance(address(usdc), provider) == 75_000_000, "provider credit mismatch");
        require(
            usdc.balanceOf(address(escrow)) == escrow.totalTokenLiabilities(address(usdc)),
            "ERC-1271 USDC solvency violated"
        );
    }

    function testSettleBatchTokenSafeIsolatesGasBombAndInvalidVouchers() public {
        vm.warp(10_000);
        uint256 swOwnerPk = 0x5555;
        MockERC1271SingleWallet sw = new MockERC1271SingleWallet(vm.addr(swOwnerPk));
        GasBombSmartWallet bomb = new GasBombSmartWallet();

        usdc.mint(client1, 100_000_000);
        vm.prank(client1);
        escrow.depositTokenFor(address(usdc), address(sw), 50_000_000);
        vm.prank(client1);
        escrow.depositTokenFor(address(usdc), address(bomb), 50_000_000);

        EscrowBatchSettlement.TokenCumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.TokenCumulativeVoucher[](5);
        uint256[] memory actuals = new uint256[](5);
        bytes[] memory sigs = new bytes[](5);

        // 0: Valid EOA
        vouchers[0] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client1,
            provider: provider,
            token: address(usdc),
            channelId: 10,
            cumulativeAuthorized: 20_000_000,
            maxCallCost: 2_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 15_000_000;
        sigs[0] = _signTokenVoucher(client1Pk, vouchers[0]);

        // 1: Adversarial GasBombSmartWallet (must be bounded by 50k gas and skipped!)
        vouchers[1] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: address(bomb),
            provider: provider,
            token: address(usdc),
            channelId: 10,
            cumulativeAuthorized: 20_000_000,
            maxCallCost: 2_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = 10_000_000;
        sigs[1] = hex"1234";

        // 2: Valid ERC-1271 1-of-1 Smart Wallet
        vouchers[2] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: address(sw),
            provider: provider,
            token: address(usdc),
            channelId: 10,
            cumulativeAuthorized: 30_000_000,
            maxCallCost: 2_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[2] = 25_000_000;
        sigs[2] = _signTokenVoucher(swOwnerPk, vouchers[2]);

        // 3: Expired voucher (skipped)
        vouchers[3] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client2,
            provider: provider,
            token: address(usdc),
            channelId: 10,
            cumulativeAuthorized: 20_000_000,
            maxCallCost: 2_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp - 1)
        });
        actuals[3] = 5_000_000;
        sigs[3] = _signTokenVoucher(client2Pk, vouchers[3]);

        // 4: Underfunded voucher (exceeds client2 500 USDC balance -> skipped)
        vouchers[4] = EscrowBatchSettlement.TokenCumulativeVoucher({
            client: client2,
            provider: provider,
            token: address(usdc),
            channelId: 11,
            cumulativeAuthorized: 900_000_000,
            maxCallCost: 900_000_000,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[4] = 800_000_000;
        sigs[4] = _signTokenVoucher(client2Pk, vouchers[4]);

        (uint256 totalDelta, uint256 settledCount, uint256 skippedCount) =
            escrow.settleBatchTokenSafe(vouchers, actuals, sigs);

        require(totalDelta == 40_000_000, "wrong safe USDC delta");
        require(settledCount == 2, "expected 2 settled vouchers");
        require(skippedCount == 3, "expected 3 skipped vouchers");
        require(escrow.tokenProviderBalance(address(usdc), provider) == 40_000_000, "wrong provider balance");
        require(
            usdc.balanceOf(address(escrow)) == escrow.totalTokenLiabilities(address(usdc)),
            "safe batch broke USDC solvency"
        );
    }

    function testSettleBatchSafeETHIsolatesGasBomb() public {
        GasBombSmartWallet bomb = new GasBombSmartWallet();
        vm.prank(client1);
        escrow.depositFor{value: 1 ether}(address(bomb));

        EscrowBatchSettlement.CumulativeVoucher[] memory vouchers =
            new EscrowBatchSettlement.CumulativeVoucher[](2);
        uint256[] memory actuals = new uint256[](2);
        bytes[] memory sigs = new bytes[](2);

        vouchers[0] = EscrowBatchSettlement.CumulativeVoucher({
            client: address(bomb),
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.5 ether,
            maxCallCost: 0.1 ether,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[0] = 0.2 ether;
        sigs[0] = hex"deadbeef";

        vouchers[1] = EscrowBatchSettlement.CumulativeVoucher({
            client: client2,
            provider: provider,
            channelId: 1,
            cumulativeAuthorized: 0.5 ether,
            maxCallCost: 0.1 ether,
            nonce: 1,
            expiry: uint64(block.timestamp + 3600)
        });
        actuals[1] = 0.3 ether;
        sigs[1] = _signVoucher(client2Pk, vouchers[1]);

        (uint256 totalDelta, uint256 settledCount, uint256 skippedCount) =
            escrow.settleBatchSafe(vouchers, actuals, sigs);

        require(totalDelta == 0.3 ether, "wrong ETH safe delta");
        require(settledCount == 1 && skippedCount == 1, "expected 1 settled + 1 skipped");
        require(address(escrow).balance == escrow.totalLiabilities(), "ETH safe solvency broken");
    }
}
