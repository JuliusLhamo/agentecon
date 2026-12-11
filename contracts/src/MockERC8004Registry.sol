// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Julius Lhamo Landes (Amortia)
pragma solidity ^0.8.26;

/// @title MockERC8004Registry
/// @notice Local EVM mock matching ERC-8004 Identity & Reputation Registry events for testing.
contract MockERC8004Registry {
    struct AgentRecord {
        address owner;
        string agentCardUri;
        int256 reputationScore;
        uint256 feedbackCount;
    }

    uint256 public nextAgentId = 1;
    mapping(uint256 => AgentRecord) public agents;

    event AgentRegistered(uint256 indexed agentId, address indexed owner, string agentCardUri);
    event FeedbackSubmitted(
        uint256 indexed agentId,
        address indexed client,
        int256 scoreDelta,
        bytes32 tag
    );

    function registerAgent(string calldata agentCardUri) external returns (uint256 agentId) {
        agentId = nextAgentId++;
        agents[agentId] = AgentRecord({
            owner: msg.sender,
            agentCardUri: agentCardUri,
            reputationScore: 0,
            feedbackCount: 0
        });
        emit AgentRegistered(agentId, msg.sender, agentCardUri);
    }

    function submitFeedback(uint256 agentId, int256 scoreDelta, bytes32 tag) external {
        AgentRecord storage rec = agents[agentId];
        require(rec.owner != address(0), "unknown agent");
        rec.reputationScore += scoreDelta;
        rec.feedbackCount += 1;
        emit FeedbackSubmitted(agentId, msg.sender, scoreDelta, tag);
    }
}
