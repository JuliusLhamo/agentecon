// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Julius Lhamo Landes (Amortia)
pragma solidity ^0.8.26;

interface IERC8004ReputationRegistry {
    function submitFeedback(uint256 agentId, int256 scoreDelta, bytes32 tag) external;
}

/// @title StakeSlashingAdapter
/// @notice Provider stake bonding, EIP-712 SLACommitment verification,
/// optimistic timeout/schema-mismatch challenge slashing, and ERC-8004 penalty logging.
contract StakeSlashingAdapter {
    enum BreachType {
        Timeout,
        SchemaMismatch
    }

    enum ChallengeStatus {
        None,
        Open,
        Refuted,
        Slashed
    }

    struct SLACommitment {
        bytes32 requestId;
        address client;
        address provider;
        uint256 agentId;
        uint64 deadlineTs;
        bytes32 expectedSchemaHash;
    }

    struct DeliveryProof {
        bytes32 requestId;
        address client;
        address provider;
        uint64 deliveredAt;
        bytes32 actualSchemaHash;
        bytes32 outputHash;
    }

    struct Challenge {
        address client;
        address provider;
        uint256 agentId;
        uint64 deadlineTs;
        bytes32 expectedSchemaHash;
        uint64 challengeDeadline;
        BreachType breachType;
        ChallengeStatus status;
        uint256 bondAmount;
    }

    bytes32 public constant EIP712_DOMAIN_TYPEHASH =
        keccak256(
            "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
        );

    bytes32 public constant SLA_COMMITMENT_TYPEHASH =
        keccak256(
            "SLACommitment(bytes32 requestId,address client,address provider,uint256 agentId,uint64 deadlineTs,bytes32 expectedSchemaHash)"
        );

    bytes32 public constant DELIVERY_PROOF_TYPEHASH =
        keccak256(
            "DeliveryProof(bytes32 requestId,address client,address provider,uint64 deliveredAt,bytes32 actualSchemaHash,bytes32 outputHash)"
        );

    bytes32 private constant NAME_HASH = keccak256("A2AMCPEconSLA");
    bytes32 private constant VERSION_HASH = keccak256("1");
    bytes32 public constant TAG_SLA_TIMEOUT = keccak256("SLA_TIMEOUT");
    bytes32 public constant TAG_SLA_SCHEMA = keccak256("SLA_SCHEMA_MISMATCH");

    uint256 private constant SECP256K1N_HALF =
        0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0;
    address public constant BURN_ADDRESS = address(0x000000000000000000000000000000000000dEaD);

    uint256 public immutable minStake;
    uint256 public immutable challengeWindow;
    uint256 public immutable slashBps; // e.g., 2000 = 20% (lambda = 0.2)
    int256 public immutable reputationPenalty; // e.g., -100
    IERC8004ReputationRegistry public immutable reputationRegistry;
    /// @notice Optional refundable anti-griefing deposit required from challengers on openSLAChallenge().
    /// Set to 0 for bondless operation; > 0 forfeits to the honest provider on refuteChallenge()
    /// and refunds to the client on finalizeSlash().
    uint256 public immutable challengerBond;

    uint256 private _reentrancyLock = 1;

    mapping(address => uint256) public providerStake;
    mapping(address => uint256) public activeChallenges;
    mapping(bytes32 => Challenge) public challenges;

    modifier nonReentrant() {
        require(_reentrancyLock == 1, "reentrant call");
        _reentrancyLock = 2;
        _;
        _reentrancyLock = 1;
    }

    event StakeDeposited(address indexed provider, uint256 addedAmount, uint256 totalStake);
    event StakeWithdrawn(address indexed provider, uint256 withdrawnAmount, uint256 remainingStake);
    event ChallengeOpened(
        bytes32 indexed requestId,
        address indexed client,
        address indexed provider,
        uint256 agentId,
        BreachType breachType,
        uint64 challengeDeadline,
        uint256 bondAmount
    );
    event ChallengeRefuted(bytes32 indexed requestId, address indexed provider, uint256 forfeitedBond);
    event ProviderSlashed(
        address indexed provider,
        bytes32 indexed requestId,
        uint256 indexed agentId,
        uint256 slashAmount,
        uint256 clientCompensation,
        uint256 burnedAmount
    );

    constructor(
        uint256 _minStake,
        uint256 _challengeWindow,
        uint256 _slashBps,
        int256 _reputationPenalty,
        address _reputationRegistry,
        uint256 _challengerBond
    ) {
        require(_slashBps > 0 && _slashBps <= 10_000, "invalid slashBps");
        require(_reputationPenalty < 0, "penalty must be negative");
        minStake = _minStake;
        challengeWindow = _challengeWindow;
        slashBps = _slashBps;
        reputationPenalty = _reputationPenalty;
        reputationRegistry = IERC8004ReputationRegistry(_reputationRegistry);
        challengerBond = _challengerBond;
    }

    function DOMAIN_SEPARATOR() public view returns (bytes32) {
        return
            keccak256(
                abi.encode(
                    EIP712_DOMAIN_TYPEHASH,
                    NAME_HASH,
                    VERSION_HASH,
                    block.chainid,
                    address(this)
                )
            );
    }

    function isBonded(address provider) external view returns (bool) {
        return providerStake[provider] >= minStake;
    }

    function stake() external payable {
        require(msg.value > 0, "zero stake");
        providerStake[msg.sender] += msg.value;
        emit StakeDeposited(msg.sender, msg.value, providerStake[msg.sender]);
    }

    function unstake(uint256 amount) external nonReentrant {
        require(amount > 0, "zero unstake");
        require(activeChallenges[msg.sender] == 0, "active challenge lock");
        require(providerStake[msg.sender] >= amount, "insufficient stake");
        providerStake[msg.sender] -= amount;
        emit StakeWithdrawn(msg.sender, amount, providerStake[msg.sender]);
        (bool ok, ) = payable(msg.sender).call{value: amount}("");
        require(ok, "unstake transfer failed");
    }

    function hashSLACommitment(SLACommitment calldata c) public pure returns (bytes32) {
        return
            keccak256(
                abi.encode(
                    SLA_COMMITMENT_TYPEHASH,
                    c.requestId,
                    c.client,
                    c.provider,
                    c.agentId,
                    c.deadlineTs,
                    c.expectedSchemaHash
                )
            );
    }

    function slaCommitmentDigest(SLACommitment calldata c) public view returns (bytes32) {
        return keccak256(abi.encodePacked("\x19\x01", DOMAIN_SEPARATOR(), hashSLACommitment(c)));
    }

    function hashDeliveryProof(DeliveryProof calldata p) public pure returns (bytes32) {
        return
            keccak256(
                abi.encode(
                    DELIVERY_PROOF_TYPEHASH,
                    p.requestId,
                    p.client,
                    p.provider,
                    p.deliveredAt,
                    p.actualSchemaHash,
                    p.outputHash
                )
            );
    }

    function deliveryProofDigest(DeliveryProof calldata p) public view returns (bytes32) {
        return keccak256(abi.encodePacked("\x19\x01", DOMAIN_SEPARATOR(), hashDeliveryProof(p)));
    }

    /// @notice Client opens an optimistic SLA breach challenge using provider's signed SLACommitment.
    /// @dev Must attach `msg.value == challengerBond` (0 when deployed in bondless mode).
    function openSLAChallenge(
        SLACommitment calldata commitment,
        bytes calldata providerSig,
        BreachType breachType
    ) external payable {
        require(msg.sender == commitment.client, "only client");
        require(msg.value == challengerBond, "incorrect challenger bond");
        // slither-disable-next-line incorrect-equality
        require(challenges[commitment.requestId].status == ChallengeStatus.None, "challenge exists");
        require(providerStake[commitment.provider] > 0, "provider has no stake");

        if (breachType == BreachType.Timeout) {
            require(block.timestamp > commitment.deadlineTs, "deadline not passed");
        }

        address signer = _recoverSigner(slaCommitmentDigest(commitment), providerSig);
        require(signer != address(0) && signer == commitment.provider, "invalid provider sig");

        uint64 challengeDeadline = uint64(block.timestamp + challengeWindow);
        challenges[commitment.requestId] = Challenge({
            client: commitment.client,
            provider: commitment.provider,
            agentId: commitment.agentId,
            deadlineTs: commitment.deadlineTs,
            expectedSchemaHash: commitment.expectedSchemaHash,
            challengeDeadline: challengeDeadline,
            breachType: breachType,
            status: ChallengeStatus.Open,
            bondAmount: msg.value
        });
        activeChallenges[commitment.provider] += 1;

        emit ChallengeOpened(
            commitment.requestId,
            commitment.client,
            commitment.provider,
            commitment.agentId,
            breachType,
            challengeDeadline,
            msg.value
        );
    }

    /// @notice Provider refutes an open challenge with a client-signed DeliveryProof proving timely & schema-valid delivery.
    /// @dev If a non-zero challenger bond was posted, it is forfeited to the honest provider (CEI + nonReentrant).
    function refuteChallenge(DeliveryProof calldata proof, bytes calldata clientSig) external nonReentrant {
        Challenge storage ch = challenges[proof.requestId];
        require(ch.status == ChallengeStatus.Open, "challenge not open");
        require(block.timestamp <= ch.challengeDeadline, "challenge window elapsed");
        require(proof.client == ch.client && proof.provider == ch.provider, "party mismatch");
        require(proof.deliveredAt <= ch.deadlineTs, "delivery was late");
        require(proof.actualSchemaHash == ch.expectedSchemaHash, "schema hash mismatch");

        address signer = _recoverSigner(deliveryProofDigest(proof), clientSig);
        require(signer != address(0) && signer == ch.client, "invalid client sig");

        uint256 forfeitedBond = ch.bondAmount;
        address provider = ch.provider;
        ch.status = ChallengeStatus.Refuted;
        ch.bondAmount = 0;
        activeChallenges[provider] -= 1;

        emit ChallengeRefuted(proof.requestId, provider, forfeitedBond);

        if (forfeitedBond > 0) {
            (bool okProv, ) = payable(provider).call{value: forfeitedBond}("");
            require(okProv, "bond transfer failed");
        }
    }

    /// @notice Finalize slashing after the optimistic challenge window expires unrefuted.
    /// @dev Refunds any posted challenger bond to the client alongside the 50% slash compensation.
    function finalizeSlash(bytes32 requestId) external nonReentrant returns (uint256 slashAmount) {
        Challenge storage ch = challenges[requestId];
        require(ch.status == ChallengeStatus.Open, "challenge not open");
        require(block.timestamp > ch.challengeDeadline, "challenge window active");

        address provider = ch.provider;
        address client = ch.client;
        uint256 bondRefund = ch.bondAmount;
        uint256 currentStake = providerStake[provider];
        slashAmount = (currentStake * slashBps) / 10_000;
        if (slashAmount == 0 && currentStake > 0) {
            slashAmount = currentStake;
        }

        uint256 clientComp = slashAmount / 2;
        uint256 burnAmt = slashAmount - clientComp;

        // Effects & events before external interactions (CEI)
        ch.status = ChallengeStatus.Slashed;
        ch.bondAmount = 0;
        activeChallenges[provider] -= 1;
        providerStake[provider] = currentStake - slashAmount;

        emit ProviderSlashed(provider, requestId, ch.agentId, slashAmount, clientComp, burnAmt);

        // Log objective negative reputation in ERC-8004 registry if configured
        if (address(reputationRegistry) != address(0)) {
            bytes32 tag = ch.breachType == BreachType.Timeout ? TAG_SLA_TIMEOUT : TAG_SLA_SCHEMA;
            reputationRegistry.submitFeedback(ch.agentId, reputationPenalty, tag);
        }

        uint256 totalClientPayout = clientComp + bondRefund;
        if (totalClientPayout > 0) {
            (bool okClient, ) = payable(client).call{value: totalClientPayout}("");
            require(okClient, "client compensation failed");
        }
        if (burnAmt > 0) {
            (bool okBurn, ) = payable(BURN_ADDRESS).call{value: burnAmt}("");
            require(okBurn, "burn transfer failed");
        }
    }

    function _recoverSigner(bytes32 digest, bytes memory sig) internal pure returns (address) {
        if (sig.length != 65) return address(0);
        bytes32 r;
        bytes32 s;
        uint8 v;
        assembly {
            r := mload(add(sig, 32))
            s := mload(add(sig, 64))
            v := byte(0, mload(add(sig, 96)))
        }
        if (v < 27) v += 27;
        if (v != 27 && v != 28) return address(0);
        if (uint256(s) > SECP256K1N_HALF) return address(0);
        return ecrecover(digest, v, r, s);
    }
}
