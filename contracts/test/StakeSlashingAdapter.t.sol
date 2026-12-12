// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

import {MockERC8004Registry} from "../src/MockERC8004Registry.sol";
import {StakeSlashingAdapter} from "../src/StakeSlashingAdapter.sol";

interface Vm {
    function addr(uint256 privateKey) external returns (address);
    function sign(uint256 privateKey, bytes32 digest) external returns (uint8 v, bytes32 r, bytes32 s);
    function deal(address who, uint256 newBalance) external;
    function prank(address msgSender) external;
    function warp(uint256 newTimestamp) external;
    function expectRevert(bytes calldata revertData) external;
}

contract StakeSlashingAdapterTest {
    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    MockERC8004Registry private registry;
    StakeSlashingAdapter private adapter;

    uint256 private providerPk = 0xCAFE;
    uint256 private clientPk = 0xA11CE;
    address private provider;
    address private client;
    uint256 private agentId;

    bytes32 private constant SCHEMA_HASH = keccak256("json-schema:analysis-v1");

    function setUp() public {
        provider = vm.addr(providerPk);
        client = vm.addr(clientPk);
        vm.deal(provider, 10 ether);
        vm.deal(client, 10 ether);

        registry = new MockERC8004Registry();
        adapter = new StakeSlashingAdapter(
            1 ether, // minStake
            300, // challengeWindow (5 min)
            2000, // slashBps (20%)
            -100, // reputationPenalty
            address(registry),
            0 // challengerBond (0 = bondless mode)
        );

        vm.prank(provider);
        agentId = registry.registerAgent("http://provider.local/.well-known/agent.json");

        vm.prank(provider);
        adapter.stake{value: 5 ether}();
    }

    function _signCommitment(
        StakeSlashingAdapter.SLACommitment memory c
    ) internal returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(providerPk, adapter.slaCommitmentDigest(c));
        return abi.encodePacked(r, s, v);
    }

    function _signDelivery(
        StakeSlashingAdapter.DeliveryProof memory p
    ) internal returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(clientPk, adapter.deliveryProofDigest(p));
        return abi.encodePacked(r, s, v);
    }

    function testTimeoutSlashAndERC8004Penalty() public {
        vm.warp(1000);
        bytes32 reqId = keccak256("req-timeout-1");
        StakeSlashingAdapter.SLACommitment memory c = StakeSlashingAdapter.SLACommitment({
            requestId: reqId,
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 1010,
            expectedSchemaHash: SCHEMA_HASH
        });
        bytes memory provSig = _signCommitment(c);

        // Move past SLA deadline and open timeout challenge
        vm.warp(1015);
        vm.prank(client);
        adapter.openSLAChallenge(c, provSig, StakeSlashingAdapter.BreachType.Timeout);

        // Provider cannot unstake while challenge is active
        vm.prank(provider);
        vm.expectRevert("active challenge lock");
        adapter.unstake(1 ether);

        // Challenge window elapses unrefuted -> finalize slash
        uint256 clientBalBefore = client.balance;
        uint256 burnBalBefore = adapter.BURN_ADDRESS().balance;

        vm.warp(1015 + 301);
        uint256 slashed = adapter.finalizeSlash(reqId);

        require(slashed == 1 ether, "expected 20% of 5 ether");
        require(adapter.providerStake(provider) == 4 ether, "remaining stake mismatch");
        require(client.balance == clientBalBefore + 0.5 ether, "client compensation mismatch");
        require(adapter.BURN_ADDRESS().balance == burnBalBefore + 0.5 ether, "burn mismatch");

        (, , int256 repScore, uint256 fbCount) = registry.agents(agentId);
        require(repScore == -100, "ERC-8004 reputation not penalized");
        require(fbCount == 1, "ERC-8004 feedback count mismatch");
    }

    function testSchemaMismatchSlash() public {
        vm.warp(2000);
        bytes32 reqId = keccak256("req-schema-1");
        StakeSlashingAdapter.SLACommitment memory c = StakeSlashingAdapter.SLACommitment({
            requestId: reqId,
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 2060,
            expectedSchemaHash: SCHEMA_HASH
        });
        bytes memory provSig = _signCommitment(c);

        // Schema mismatch can be challenged immediately upon receiving malformed output
        vm.prank(client);
        adapter.openSLAChallenge(c, provSig, StakeSlashingAdapter.BreachType.SchemaMismatch);

        // Provider tries to refute with wrong schema hash -> must revert
        StakeSlashingAdapter.DeliveryProof memory badProof = StakeSlashingAdapter.DeliveryProof({
            requestId: reqId,
            client: client,
            provider: provider,
            deliveredAt: 2005,
            actualSchemaHash: keccak256("malformed-output"),
            outputHash: keccak256("junk")
        });
        bytes memory badClientSig = _signDelivery(badProof);
        vm.expectRevert("schema hash mismatch");
        adapter.refuteChallenge(badProof, badClientSig);

        // After challenge window, finalize slash succeeds
        vm.warp(2000 + 301);
        uint256 slashed = adapter.finalizeSlash(reqId);
        require(slashed == 1 ether, "expected schema slash");
    }

    function testRefuteChallengeWithValidDeliveryProof() public {
        vm.warp(3000);
        bytes32 reqId = keccak256("req-honest-1");
        StakeSlashingAdapter.SLACommitment memory c = StakeSlashingAdapter.SLACommitment({
            requestId: reqId,
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 3010,
            expectedSchemaHash: SCHEMA_HASH
        });
        bytes memory provSig = _signCommitment(c);

        vm.warp(3020);
        vm.prank(client);
        adapter.openSLAChallenge(c, provSig, StakeSlashingAdapter.BreachType.Timeout);

        // Honest provider submits client-countersigned timely delivery proof
        StakeSlashingAdapter.DeliveryProof memory proof = StakeSlashingAdapter.DeliveryProof({
            requestId: reqId,
            client: client,
            provider: provider,
            deliveredAt: 3005,
            actualSchemaHash: SCHEMA_HASH,
            outputHash: keccak256("valid-result")
        });
        bytes memory clientSig = _signDelivery(proof);

        vm.prank(provider);
        adapter.refuteChallenge(proof, clientSig);

        require(adapter.providerStake(provider) == 5 ether, "honest stake must remain intact");
        require(adapter.activeChallenges(provider) == 0, "challenge lock should clear");

        // Honest provider can now unstake safely
        vm.prank(provider);
        adapter.unstake(1 ether);
        require(adapter.providerStake(provider) == 4 ether, "unstake failed");
    }

    function testRevertPrematureTimeoutChallenge() public {
        vm.warp(4000);
        StakeSlashingAdapter.SLACommitment memory c = StakeSlashingAdapter.SLACommitment({
            requestId: keccak256("req-early"),
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 4050,
            expectedSchemaHash: SCHEMA_HASH
        });
        bytes memory provSig = _signCommitment(c);

        vm.prank(client);
        vm.expectRevert("deadline not passed");
        adapter.openSLAChallenge(c, provSig, StakeSlashingAdapter.BreachType.Timeout);
    }

    function testFuzz_SlashSplitConservation(uint64 extraStakeRaw) public {
        uint256 extra = (uint256(extraStakeRaw) % 20 ether) + 1;
        vm.deal(provider, extra);
        vm.prank(provider);
        adapter.stake{value: extra}();

        uint256 initialStake = adapter.providerStake(provider);
        vm.warp(5000);
        bytes32 reqId = keccak256(abi.encodePacked("fuzz-req", extra));
        StakeSlashingAdapter.SLACommitment memory c = StakeSlashingAdapter.SLACommitment({
            requestId: reqId,
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 5010,
            expectedSchemaHash: SCHEMA_HASH
        });
        bytes memory provSig = _signCommitment(c);

        vm.warp(5020);
        vm.prank(client);
        adapter.openSLAChallenge(c, provSig, StakeSlashingAdapter.BreachType.Timeout);

        uint256 clientBefore = client.balance;
        uint256 burnBefore = adapter.BURN_ADDRESS().balance;

        vm.warp(5020 + 301);
        uint256 slashed = adapter.finalizeSlash(reqId);

        uint256 clientGain = client.balance - clientBefore;
        uint256 burnGain = adapter.BURN_ADDRESS().balance - burnBefore;
        require(clientGain + burnGain == slashed, "slash split conservation violated");
        require(adapter.providerStake(provider) + slashed == initialStake, "stake conservation violated");
    }

    // =========================================================================
    // v0.5.0 ANTI-GRIEFING REFUNDABLE CHALLENGER BOND TESTS (TN-07)
    // =========================================================================

    function testChallengerBondForfeitsToHonestProvider() public {
        uint256 bond = 0.001 ether;
        StakeSlashingAdapter bonded = new StakeSlashingAdapter(
            1 ether,
            300,
            2000,
            -100,
            address(registry),
            bond
        );
        vm.prank(provider);
        bonded.stake{value: 5 ether}();

        vm.warp(6000);
        bytes32 reqRefute = keccak256("req-bonded-refute");
        StakeSlashingAdapter.SLACommitment memory c1 = StakeSlashingAdapter.SLACommitment({
            requestId: reqRefute,
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 6010,
            expectedSchemaHash: SCHEMA_HASH
        });
        (uint8 v1, bytes32 r1, bytes32 s1) = vm.sign(providerPk, bonded.slaCommitmentDigest(c1));
        bytes memory sig1 = abi.encodePacked(r1, s1, v1);

        // Missing bond reverts
        vm.warp(6020);
        vm.prank(client);
        vm.expectRevert("incorrect challenger bond");
        bonded.openSLAChallenge(c1, sig1, StakeSlashingAdapter.BreachType.Timeout);

        // Posting exact bond opens challenge
        uint256 clientStart = client.balance;
        uint256 provStart = provider.balance;
        vm.prank(client);
        bonded.openSLAChallenge{value: bond}(c1, sig1, StakeSlashingAdapter.BreachType.Timeout);
        require(client.balance == clientStart - bond, "bond not debited from client");

        // Honest provider refutes -> receives the forfeited challenger bond
        StakeSlashingAdapter.DeliveryProof memory p1 = StakeSlashingAdapter.DeliveryProof({
            requestId: reqRefute,
            client: client,
            provider: provider,
            deliveredAt: 6005,
            actualSchemaHash: SCHEMA_HASH,
            outputHash: keccak256("honest-output")
        });
        (uint8 v2, bytes32 r2, bytes32 s2) = vm.sign(clientPk, bonded.deliveryProofDigest(p1));
        bytes memory clientSig1 = abi.encodePacked(r2, s2, v2);

        vm.prank(provider);
        bonded.refuteChallenge(p1, clientSig1);
        require(provider.balance == provStart + bond, "honest provider did not receive forfeited bond");
        require(address(bonded).balance == 5 ether, "contract balance mismatch after refutation");
    }

    function testChallengerBondRefundsToClientOnSlash() public {
        uint256 bond = 0.001 ether;
        StakeSlashingAdapter bonded = new StakeSlashingAdapter(
            1 ether,
            300,
            2000,
            -100,
            address(registry),
            bond
        );
        vm.prank(provider);
        bonded.stake{value: 5 ether}();

        vm.warp(7000);
        bytes32 reqSlash = keccak256("req-bonded-slash");
        StakeSlashingAdapter.SLACommitment memory c2 = StakeSlashingAdapter.SLACommitment({
            requestId: reqSlash,
            client: client,
            provider: provider,
            agentId: agentId,
            deadlineTs: 7015,
            expectedSchemaHash: SCHEMA_HASH
        });
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(providerPk, bonded.slaCommitmentDigest(c2));
        bytes memory sig2 = abi.encodePacked(r, s, v);

        vm.warp(7020);
        uint256 clientPreSlash = client.balance;
        vm.prank(client);
        bonded.openSLAChallenge{value: bond}(c2, sig2, StakeSlashingAdapter.BreachType.Timeout);
        require(client.balance == clientPreSlash - bond, "bond not debited");

        vm.warp(7020 + 301);
        uint256 slashed = bonded.finalizeSlash(reqSlash);
        require(slashed == 1 ether, "expected 20% slash of 5 ether");
        require(client.balance == clientPreSlash + 0.5 ether, "client did not receive bond refund + 50% slash");
        require(address(bonded).balance == 4 ether, "contract balance mismatch after bonded slash");
    }
}
