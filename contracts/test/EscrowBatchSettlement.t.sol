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
}
