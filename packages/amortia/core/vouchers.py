"""EIP-712 signing, verification, and x402 header codecs matching EscrowBatchSettlement.sol."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import asdict
from typing import Any

from eth_account import Account
from eth_account.messages import encode_defunct, encode_typed_data
from web3 import Web3

from amortia.core.schemas import (
    CumulativeVoucher,
    DeliveryProof,
    MeteredReceipt,
    SLACommitment,
    TokenCumulativeVoucher,
)


class ReceiptVerificationError(RuntimeError):
    """Raised when a provider's signed X-PAYMENT-RESPONSE receipt fails cryptographic audit."""

EIP712_DOMAIN_NAME = "A2AMCPEcon"
EIP712_SLA_DOMAIN_NAME = "A2AMCPEconSLA"
EIP712_DOMAIN_VERSION = "1"


def _hex_to_bytes32(value: str) -> bytes:
    raw = bytes.fromhex(value.removeprefix("0x"))
    if len(raw) != 32:
        raise ValueError(f"Expected 32-byte hex string, got {len(raw)} bytes")
    return raw


def build_voucher_typed_data(
    voucher: CumulativeVoucher,
    chain_id: int,
    verifying_contract: str,
) -> dict[str, Any]:
    """Build exact EIP-712 structured payload matching EscrowBatchSettlement.sol."""
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "CumulativeVoucher": [
                {"name": "client", "type": "address"},
                {"name": "provider", "type": "address"},
                {"name": "channelId", "type": "uint256"},
                {"name": "cumulativeAuthorized", "type": "uint256"},
                {"name": "maxCallCost", "type": "uint256"},
                {"name": "nonce", "type": "uint64"},
                {"name": "expiry", "type": "uint64"},
            ],
        },
        "primaryType": "CumulativeVoucher",
        "domain": {
            "name": EIP712_DOMAIN_NAME,
            "version": EIP712_DOMAIN_VERSION,
            "chainId": chain_id,
            "verifyingContract": verifying_contract,
        },
        "message": {
            "client": voucher.client,
            "provider": voucher.provider,
            "channelId": voucher.channel_id,
            "cumulativeAuthorized": voucher.cumulative_authorized,
            "maxCallCost": voucher.max_call_cost,
            "nonce": voucher.nonce,
            "expiry": voucher.expiry,
        },
    }


def sign_cumulative_voucher(
    voucher: CumulativeVoucher,
    private_key: str,
    chain_id: int,
    verifying_contract: str,
) -> CumulativeVoucher:
    """Sign a CumulativeVoucher using EIP-712 and return a new signed instance."""
    payload = build_voucher_typed_data(voucher, chain_id, verifying_contract)
    signable = encode_typed_data(full_message=payload)
    signed = Account.sign_message(signable, private_key=private_key)
    sig_hex = "0x" + signed.signature.hex().removeprefix("0x")
    return CumulativeVoucher(
        client=voucher.client,
        provider=voucher.provider,
        channel_id=voucher.channel_id,
        cumulative_authorized=voucher.cumulative_authorized,
        max_call_cost=voucher.max_call_cost,
        nonce=voucher.nonce,
        expiry=voucher.expiry,
        signature=sig_hex,
    )


def recover_voucher_signer(
    voucher: CumulativeVoucher,
    chain_id: int,
    verifying_contract: str,
) -> str:
    """Recover the checksummed EVM address that signed a CumulativeVoucher."""
    payload = build_voucher_typed_data(voucher, chain_id, verifying_contract)
    signable = encode_typed_data(full_message=payload)
    return Account.recover_message(signable, signature=voucher.signature)


def build_token_voucher_typed_data(
    voucher: TokenCumulativeVoucher,
    chain_id: int,
    verifying_contract: str,
) -> dict[str, Any]:
    """Build exact EIP-712 payload matching EscrowBatchSettlement.sol::TokenCumulativeVoucher."""
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "TokenCumulativeVoucher": [
                {"name": "client", "type": "address"},
                {"name": "provider", "type": "address"},
                {"name": "token", "type": "address"},
                {"name": "channelId", "type": "uint256"},
                {"name": "cumulativeAuthorized", "type": "uint256"},
                {"name": "maxCallCost", "type": "uint256"},
                {"name": "nonce", "type": "uint64"},
                {"name": "expiry", "type": "uint64"},
            ],
        },
        "primaryType": "TokenCumulativeVoucher",
        "domain": {
            "name": EIP712_DOMAIN_NAME,
            "version": EIP712_DOMAIN_VERSION,
            "chainId": chain_id,
            "verifyingContract": verifying_contract,
        },
        "message": {
            "client": Web3.to_checksum_address(voucher.client),
            "provider": Web3.to_checksum_address(voucher.provider),
            "token": Web3.to_checksum_address(voucher.token),
            "channelId": voucher.channel_id,
            "cumulativeAuthorized": voucher.cumulative_authorized,
            "maxCallCost": voucher.max_call_cost,
            "nonce": voucher.nonce,
            "expiry": voucher.expiry,
        },
    }


def sign_token_cumulative_voucher(
    voucher: TokenCumulativeVoucher,
    private_key: str,
    chain_id: int,
    verifying_contract: str,
) -> TokenCumulativeVoucher:
    """Sign an ERC-20 TokenCumulativeVoucher (e.g., Base USDC) using EIP-712."""
    payload = build_token_voucher_typed_data(voucher, chain_id, verifying_contract)
    signable = encode_typed_data(full_message=payload)
    signed = Account.sign_message(signable, private_key=private_key)
    sig_hex = "0x" + signed.signature.hex().removeprefix("0x")
    return TokenCumulativeVoucher(
        client=Web3.to_checksum_address(voucher.client),
        provider=Web3.to_checksum_address(voucher.provider),
        token=Web3.to_checksum_address(voucher.token),
        channel_id=voucher.channel_id,
        cumulative_authorized=voucher.cumulative_authorized,
        max_call_cost=voucher.max_call_cost,
        nonce=voucher.nonce,
        expiry=voucher.expiry,
        signature=sig_hex,
    )


def recover_token_voucher_signer(
    voucher: TokenCumulativeVoucher,
    chain_id: int,
    verifying_contract: str,
) -> str:
    """Recover the checksummed EVM address that signed a TokenCumulativeVoucher."""
    payload = build_token_voucher_typed_data(voucher, chain_id, verifying_contract)
    signable = encode_typed_data(full_message=payload)
    return Account.recover_message(signable, signature=voucher.signature)


def compute_canonical_json_hash(payload: dict[str, Any]) -> str:
    """Compute a 0x-prefixed SHA-256 hash over canonical sorted JSON (matches amortia.proxy output_hash)."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "0x" + hashlib.sha256(encoded).hexdigest()


def _receipt_signing_body(receipt: MeteredReceipt) -> str:
    return json.dumps(
        {
            "request_id": receipt.request_id,
            "client": receipt.client,
            "provider": receipt.provider,
            "actual_cost": receipt.actual_cost,
            "completed_at": receipt.completed_at,
            "output_hash": receipt.output_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def sign_metered_receipt(receipt: MeteredReceipt, provider_private_key: str) -> MeteredReceipt:
    """Sign a provider metered receipt for client-side accounting and SLA audit."""
    body = _receipt_signing_body(receipt)
    signed = Account.sign_message(encode_defunct(text=body), private_key=provider_private_key)
    sig_hex = "0x" + signed.signature.hex().removeprefix("0x")
    return MeteredReceipt(
        request_id=receipt.request_id,
        client=receipt.client,
        provider=receipt.provider,
        actual_cost=receipt.actual_cost,
        completed_at=receipt.completed_at,
        output_hash=receipt.output_hash,
        signature=sig_hex,
    )


def recover_receipt_signer(receipt: MeteredReceipt) -> str:
    """Recover the checksummed EVM address that signed a MeteredReceipt."""
    if not receipt.signature:
        raise ReceiptVerificationError("MeteredReceipt is missing provider signature")
    body = _receipt_signing_body(receipt)
    try:
        recovered = Account.recover_message(encode_defunct(text=body), signature=receipt.signature)
    except Exception as exc:
        raise ReceiptVerificationError(f"Malformed receipt signature: {exc}") from exc
    return Web3.to_checksum_address(recovered)


def verify_metered_receipt(
    receipt: MeteredReceipt,
    response_json: dict[str, Any] | None = None,
    expected_provider: str | None = None,
    expected_client: str | None = None,
    max_call_cost: int | None = None,
) -> str:
    """Cryptographically verify a provider's X-PAYMENT-RESPONSE receipt.

    Checks:
      1. EIP-191 signature recovers `receipt.provider` (and `expected_provider` if supplied).
      2. `receipt.output_hash` matches SHA-256 of canonical `response_json` (if supplied).
      3. `receipt.client` matches `expected_client` (if supplied).
      4. `0 <= receipt.actual_cost <= max_call_cost` (if `max_call_cost` supplied).

    Returns the checksummed verified provider signer address.
    """
    recovered = recover_receipt_signer(receipt)
    receipt_provider = Web3.to_checksum_address(receipt.provider)
    if recovered != receipt_provider:
        raise ReceiptVerificationError(
            f"Receipt signer {recovered} does not match receipt.provider {receipt_provider}"
        )
    if expected_provider is not None:
        exp_prov = Web3.to_checksum_address(expected_provider)
        if recovered != exp_prov:
            raise ReceiptVerificationError(
                f"Receipt signer {recovered} does not match expected provider {exp_prov}"
            )
    if expected_client is not None:
        exp_cli = Web3.to_checksum_address(expected_client)
        rec_cli = Web3.to_checksum_address(receipt.client)
        if rec_cli != exp_cli:
            raise ReceiptVerificationError(
                f"Receipt client {rec_cli} does not match expected client {exp_cli}"
            )
    if receipt.actual_cost < 0:
        raise ReceiptVerificationError(f"Receipt actual_cost cannot be negative: {receipt.actual_cost}")
    if max_call_cost is not None and receipt.actual_cost > max_call_cost:
        raise ReceiptVerificationError(
            f"Provider overcharged: actual_cost={receipt.actual_cost} > max_call_cost={max_call_cost}"
        )
    if response_json is not None:
        expected_hash = compute_canonical_json_hash(response_json)
        if receipt.output_hash != expected_hash:
            raise ReceiptVerificationError(
                f"Response output_hash mismatch: receipt={receipt.output_hash}, computed={expected_hash}"
            )
    return recovered


def encode_payment_header(voucher: CumulativeVoucher) -> str:
    """Encode a signed CumulativeVoucher for the x402 X-PAYMENT HTTP header."""
    raw = json.dumps(asdict(voucher), separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_payment_header(header_value: str) -> CumulativeVoucher:
    """Decode an X-PAYMENT header back into a CumulativeVoucher."""
    raw = base64.urlsafe_b64decode(header_value.encode("ascii"))
    data = json.loads(raw.decode("utf-8"))
    return CumulativeVoucher(**data)


def encode_receipt_header(receipt: MeteredReceipt) -> str:
    """Encode a signed MeteredReceipt for the X-PAYMENT-RESPONSE header."""
    raw = json.dumps(asdict(receipt), separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_receipt_header(header_value: str) -> MeteredReceipt:
    """Decode an X-PAYMENT-RESPONSE header back into a MeteredReceipt."""
    raw = base64.urlsafe_b64decode(header_value.encode("ascii"))
    data = json.loads(raw.decode("utf-8"))
    return MeteredReceipt(**data)


def build_sla_commitment_typed_data(
    commitment: SLACommitment,
    chain_id: int,
    verifying_contract: str,
) -> dict[str, Any]:
    """Build exact EIP-712 payload matching StakeSlashingAdapter.sol::SLACommitment."""
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "SLACommitment": [
                {"name": "requestId", "type": "bytes32"},
                {"name": "client", "type": "address"},
                {"name": "provider", "type": "address"},
                {"name": "agentId", "type": "uint256"},
                {"name": "deadlineTs", "type": "uint64"},
                {"name": "expectedSchemaHash", "type": "bytes32"},
            ],
        },
        "primaryType": "SLACommitment",
        "domain": {
            "name": EIP712_SLA_DOMAIN_NAME,
            "version": EIP712_DOMAIN_VERSION,
            "chainId": chain_id,
            "verifyingContract": verifying_contract,
        },
        "message": {
            "requestId": _hex_to_bytes32(commitment.request_id),
            "client": commitment.client,
            "provider": commitment.provider,
            "agentId": commitment.agent_id,
            "deadlineTs": commitment.deadline_ts,
            "expectedSchemaHash": _hex_to_bytes32(commitment.expected_schema_hash),
        },
    }


def sign_sla_commitment(
    commitment: SLACommitment,
    provider_private_key: str,
    chain_id: int,
    verifying_contract: str,
) -> SLACommitment:
    """Sign an SLACommitment using EIP-712 matching StakeSlashingAdapter.sol."""
    payload = build_sla_commitment_typed_data(commitment, chain_id, verifying_contract)
    signed = Account.sign_message(encode_typed_data(full_message=payload), private_key=provider_private_key)
    sig_hex = "0x" + signed.signature.hex().removeprefix("0x")
    return SLACommitment(
        request_id=commitment.request_id,
        client=commitment.client,
        provider=commitment.provider,
        agent_id=commitment.agent_id,
        deadline_ts=commitment.deadline_ts,
        expected_schema_hash=commitment.expected_schema_hash,
        signature=sig_hex,
    )


def recover_sla_commitment_signer(
    commitment: SLACommitment,
    chain_id: int,
    verifying_contract: str,
) -> str:
    payload = build_sla_commitment_typed_data(commitment, chain_id, verifying_contract)
    return Account.recover_message(encode_typed_data(full_message=payload), signature=commitment.signature)


def build_delivery_proof_typed_data(
    proof: DeliveryProof,
    chain_id: int,
    verifying_contract: str,
) -> dict[str, Any]:
    """Build exact EIP-712 payload matching StakeSlashingAdapter.sol::DeliveryProof."""
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "DeliveryProof": [
                {"name": "requestId", "type": "bytes32"},
                {"name": "client", "type": "address"},
                {"name": "provider", "type": "address"},
                {"name": "deliveredAt", "type": "uint64"},
                {"name": "actualSchemaHash", "type": "bytes32"},
                {"name": "outputHash", "type": "bytes32"},
            ],
        },
        "primaryType": "DeliveryProof",
        "domain": {
            "name": EIP712_SLA_DOMAIN_NAME,
            "version": EIP712_DOMAIN_VERSION,
            "chainId": chain_id,
            "verifyingContract": verifying_contract,
        },
        "message": {
            "requestId": _hex_to_bytes32(proof.request_id),
            "client": proof.client,
            "provider": proof.provider,
            "deliveredAt": proof.delivered_at,
            "actualSchemaHash": _hex_to_bytes32(proof.actual_schema_hash),
            "outputHash": _hex_to_bytes32(proof.output_hash),
        },
    }


def sign_delivery_proof(
    proof: DeliveryProof,
    client_private_key: str,
    chain_id: int,
    verifying_contract: str,
) -> DeliveryProof:
    payload = build_delivery_proof_typed_data(proof, chain_id, verifying_contract)
    signed = Account.sign_message(encode_typed_data(full_message=payload), private_key=client_private_key)
    sig_hex = "0x" + signed.signature.hex().removeprefix("0x")
    return DeliveryProof(
        request_id=proof.request_id,
        client=proof.client,
        provider=proof.provider,
        delivered_at=proof.delivered_at,
        actual_schema_hash=proof.actual_schema_hash,
        output_hash=proof.output_hash,
        signature=sig_hex,
    )


def encode_sla_header(commitment: SLACommitment) -> str:
    raw = json.dumps(asdict(commitment), separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_sla_header(header_value: str) -> SLACommitment:
    raw = base64.urlsafe_b64decode(header_value.encode("ascii"))
    data = json.loads(raw.decode("utf-8"))
    return SLACommitment(**data)
