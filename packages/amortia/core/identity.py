"""W3C Decentralized Identifiers (DID) and ERC-8004 on-chain identity resolution & verification.

Format:
    did:erc8004:<chain_id>:<registry_checksum_address>:<agent_id>

Example (Base Sepolia):
    did:erc8004:84532:0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca:1
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from web3 import Web3

DEFAULT_ANVIL_ERC8004_REGISTRY = "0x0000000000000000000000000000000000008004"
BASE_SEPOLIA_ERC8004_REGISTRY = "0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca"

ERC8004_REGISTRY_ABI = [
    {
        "inputs": [{"name": "", "type": "uint256"}],
        "name": "agents",
        "outputs": [
            {"name": "owner", "type": "address"},
            {"name": "agentCardUri", "type": "string"},
            {"name": "reputationScore", "type": "int256"},
            {"name": "feedbackCount", "type": "uint256"},
        ],
        "stateMutability": "view",
        "type": "function",
    }
]


class IdentityVerificationError(RuntimeError):
    """Raised when an agent's DID or ERC-8004 on-chain owner binding fails verification."""


@dataclass(frozen=True)
class AgentDID:
    """Parsed canonical W3C DID anchored to an ERC-8004 registry contract."""

    chain_id: int
    registry_address: str
    agent_id: int

    @property
    def did(self) -> str:
        return f"did:erc8004:{self.chain_id}:{self.registry_address}:{self.agent_id}"


@dataclass(frozen=True)
class ResolvedAgentIdentity:
    """Resolved ERC-8004 on-chain record for an agent DID."""

    did: str
    chain_id: int
    registry_address: str
    agent_id: int
    owner: str
    agent_card_uri: str = ""
    reputation_score: int = 0
    feedback_count: int = 0
    resolved_at: float = 0.0


def format_agent_did(chain_id: int, registry_address: str, agent_id: int) -> str:
    """Format a canonical W3C DID for an ERC-8004 registered agent."""
    if chain_id <= 0:
        raise ValueError(f"chain_id must be positive, got {chain_id}")
    if agent_id <= 0:
        raise ValueError(f"agent_id must be positive, got {agent_id}")
    checksum_registry = Web3.to_checksum_address(registry_address)
    return f"did:erc8004:{chain_id}:{checksum_registry}:{agent_id}"


def parse_agent_did(did: str) -> AgentDID:
    """Parse and validate a `did:erc8004:<chain_id>:<registry>:<agent_id>` string."""
    parts = did.strip().split(":")
    if len(parts) != 5 or parts[0] != "did" or parts[1] != "erc8004":
        raise IdentityVerificationError(
            f"Malformed ERC-8004 DID '{did}'; expected did:erc8004:<chainId>:<registry>:<agentId>"
        )
    try:
        chain_id = int(parts[2])
        agent_id = int(parts[4])
    except ValueError as exc:
        raise IdentityVerificationError(f"Invalid numeric field in DID '{did}'") from exc
    if chain_id <= 0 or agent_id <= 0:
        raise IdentityVerificationError(f"chain_id and agent_id must be positive in DID '{did}'")
    try:
        registry = Web3.to_checksum_address(parts[3])
    except Exception as exc:
        raise IdentityVerificationError(f"Invalid registry address in DID '{did}'") from exc
    return AgentDID(chain_id=chain_id, registry_address=registry, agent_id=agent_id)


def build_did_document(
    did: str,
    owner_address: str,
    service_endpoint: str | None = None,
    agent_card_uri: str | None = None,
) -> dict[str, Any]:
    """Construct a W3C DID Core v1.0 document binding the ERC-8004 DID to its EVM signing key."""
    parsed = parse_agent_did(did)
    checksum_owner = Web3.to_checksum_address(owner_address)
    key_id = f"{parsed.did}#controller-key"
    services: list[dict[str, Any]] = []
    if service_endpoint:
        services.append(
            {
                "id": f"{parsed.did}#agent-endpoint",
                "type": "A2AMCPService",
                "serviceEndpoint": service_endpoint,
            }
        )
    if agent_card_uri:
        services.append(
            {
                "id": f"{parsed.did}#agent-card",
                "type": "A2AAgentCard",
                "serviceEndpoint": agent_card_uri,
            }
        )
    return {
        "@context": [
            "https://www.w3.org/ns/did/v1",
            "https://w3id.org/security/suites/secp256k1recovery-2020/v2",
        ],
        "id": parsed.did,
        "controller": f"did:pkh:eip155:{parsed.chain_id}:{checksum_owner}",
        "verificationMethod": [
            {
                "id": key_id,
                "type": "EcdsaSecp256k1RecoveryMethod2020",
                "controller": parsed.did,
                "blockchainAccountId": f"eip155:{parsed.chain_id}:{checksum_owner}",
            }
        ],
        "authentication": [key_id],
        "assertionMethod": [key_id],
        "service": services,
    }


class ERC8004IdentityResolver:
    """Resolves and caches ERC-8004 on-chain identities with optional static overrides for testing."""

    def __init__(
        self,
        rpc_url: str | None = None,
        cache_ttl_seconds: float = 300.0,
        static_records: dict[str, ResolvedAgentIdentity] | None = None,
    ) -> None:
        self.rpc_url = rpc_url
        self.cache_ttl_seconds = cache_ttl_seconds
        self._static: dict[str, ResolvedAgentIdentity] = {}
        self._cache: dict[str, ResolvedAgentIdentity] = {}
        if static_records:
            for did, rec in static_records.items():
                canonical = parse_agent_did(did).did
                self._static[canonical] = rec

    def register_static(
        self,
        did: str,
        owner: str,
        agent_card_uri: str = "",
        reputation_score: int = 0,
        feedback_count: int = 0,
    ) -> ResolvedAgentIdentity:
        """Register an in-memory identity record (useful for offline tests and local demos)."""
        parsed = parse_agent_did(did)
        record = ResolvedAgentIdentity(
            did=parsed.did,
            chain_id=parsed.chain_id,
            registry_address=parsed.registry_address,
            agent_id=parsed.agent_id,
            owner=Web3.to_checksum_address(owner),
            agent_card_uri=agent_card_uri,
            reputation_score=reputation_score,
            feedback_count=feedback_count,
            resolved_at=time.time(),
        )
        self._static[parsed.did] = record
        return record

    def resolve(self, did: str) -> ResolvedAgentIdentity:
        """Resolve an ERC-8004 DID from static records, TTL cache, or live L2 RPC."""
        parsed = parse_agent_did(did)
        canonical = parsed.did

        if canonical in self._static:
            return self._static[canonical]

        cached = self._cache.get(canonical)
        now = time.time()
        if cached is not None and (now - cached.resolved_at) <= self.cache_ttl_seconds:
            return cached

        if not self.rpc_url:
            raise IdentityVerificationError(
                f"Cannot resolve DID '{canonical}': no static record and no rpc_url configured"
            )

        w3 = Web3(Web3.HTTPProvider(self.rpc_url))
        contract = w3.eth.contract(address=parsed.registry_address, abi=ERC8004_REGISTRY_ABI)
        owner, agent_card_uri, rep_score, fb_count = contract.functions.agents(parsed.agent_id).call()
        checksum_owner = Web3.to_checksum_address(owner)
        if checksum_owner == "0x0000000000000000000000000000000000000000":
            raise IdentityVerificationError(f"ERC-8004 agent not registered on-chain: {canonical}")

        record = ResolvedAgentIdentity(
            did=canonical,
            chain_id=parsed.chain_id,
            registry_address=parsed.registry_address,
            agent_id=parsed.agent_id,
            owner=checksum_owner,
            agent_card_uri=str(agent_card_uri),
            reputation_score=int(rep_score),
            feedback_count=int(fb_count),
            resolved_at=now,
        )
        self._cache[canonical] = record
        return record

    def verify_provider_identity(
        self,
        did: str,
        claimed_provider: str,
        expected_chain_id: int | None = None,
        min_reputation: int | None = None,
    ) -> ResolvedAgentIdentity:
        """Verify that `claimed_provider` matches the registered ERC-8004 owner for `did`."""
        parsed = parse_agent_did(did)
        if expected_chain_id is not None and parsed.chain_id != expected_chain_id:
            raise IdentityVerificationError(
                f"DID chain_id={parsed.chain_id} does not match expected chain_id={expected_chain_id}"
            )
        record = self.resolve(parsed.did)
        checksum_claimed = Web3.to_checksum_address(claimed_provider)
        if record.owner != checksum_claimed:
            raise IdentityVerificationError(
                f"Provider address mismatch for {parsed.did}: "
                f"ERC-8004 owner={record.owner}, claimed={checksum_claimed}"
            )
        if min_reputation is not None and record.reputation_score < min_reputation:
            raise IdentityVerificationError(
                f"Provider {parsed.did} reputation {record.reputation_score} < min {min_reputation}"
            )
        return record
