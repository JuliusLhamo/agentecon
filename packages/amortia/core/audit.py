"""Cryptographic Audit Ledger & Verifier linking DID -> task_hash -> voucher -> receipt -> L2 tx.

Each call is persisted as a hash-chained JSONL entry (`prev_record_hash` -> `record_hash`)
so any tampering, truncation, overcharge, or forged client/provider signature is detected
offline by `verify_audit_ledger()` or the `amortia-audit verify` CLI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from web3 import Web3

from amortia.core.identity import (
    ERC8004IdentityResolver,
    IdentityVerificationError,
    parse_agent_did,
)
from amortia.core.schemas import CumulativeVoucher, MeteredReceipt
from amortia.core.vouchers import (
    ReceiptVerificationError,
    compute_canonical_json_hash,
    recover_voucher_signer,
    verify_metered_receipt,
)

GENESIS_RECORD_HASH = "0x" + "0" * 64


@dataclass(frozen=True)
class AuditRecord:
    """Single hash-chained audit entry binding task, DID, signed voucher, receipt, and L2 tx."""

    index: int
    recorded_at: int
    protocol: str  # "mcp" | "a2a"
    endpoint: str
    agent_did: str | None
    chain_id: int
    settlement_contract: str
    task_hash: str
    output_hash: str
    voucher: dict[str, Any]
    receipt: dict[str, Any]
    prev_record_hash: str
    record_hash: str
    l2_tx_hash: str | None = None


@dataclass
class AuditVerificationReport:
    """Result of cryptographically auditing a JSONL receipt ledger."""

    path: str
    valid: bool
    total_records: int
    verified_vouchers: int
    verified_receipts: int
    verified_identities: int
    total_metered_wei: int
    unique_dids: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _compute_record_hash(record_body: dict[str, Any]) -> str:
    encoded = json.dumps(record_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "0x" + hashlib.sha256(encoded).hexdigest()


class AuditLedger:
    """Append-only, hash-chained JSONL audit log for client-side verifiable agent calls."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._index = 0
        self._last_hash = GENESIS_RECORD_HASH
        self._hydrate_tail()

    def _hydrate_tail(self) -> None:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                data = json.loads(stripped)
                self._index = int(data["index"]) + 1
                self._last_hash = str(data["record_hash"])

    def append(
        self,
        *,
        protocol: str,
        endpoint: str,
        agent_did: str | None,
        chain_id: int,
        settlement_contract: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
        voucher: CumulativeVoucher,
        receipt: MeteredReceipt,
        l2_tx_hash: str | None = None,
    ) -> AuditRecord:
        body: dict[str, Any] = {
            "index": self._index,
            "recorded_at": int(time.time()),
            "protocol": protocol,
            "endpoint": endpoint,
            "agent_did": agent_did,
            "chain_id": int(chain_id),
            "settlement_contract": Web3.to_checksum_address(settlement_contract),
            "task_hash": compute_canonical_json_hash(request_payload),
            "output_hash": compute_canonical_json_hash(response_payload),
            "voucher": asdict(voucher),
            "receipt": asdict(receipt),
            "prev_record_hash": self._last_hash,
            "l2_tx_hash": l2_tx_hash,
        }
        record_hash = _compute_record_hash(body)
        record = AuditRecord(**body, record_hash=record_hash)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(record), sort_keys=True, separators=(",", ":")) + "\n")
        self._index += 1
        self._last_hash = record_hash
        return record


def verify_audit_ledger(
    path: str | Path,
    identity_resolver: ERC8004IdentityResolver | None = None,
) -> AuditVerificationReport:
    """Replay and cryptographically verify every record in a JSONL audit ledger."""
    ledger_path = Path(path)
    errors: list[str] = []
    if not ledger_path.exists():
        return AuditVerificationReport(
            path=str(ledger_path),
            valid=False,
            total_records=0,
            verified_vouchers=0,
            verified_receipts=0,
            verified_identities=0,
            total_metered_wei=0,
            errors=[f"Ledger file not found: {ledger_path}"],
        )

    prev_hash = GENESIS_RECORD_HASH
    expected_index = 0
    verified_vouchers = 0
    verified_receipts = 0
    verified_identities = 0
    total_metered = 0
    seen_dids: set[str] = set()
    channel_state: dict[tuple[str, str, int], tuple[int, int]] = {}  # (client, provider, chan) -> (nonce, metered)

    lines = [ln.strip() for ln in ledger_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    for line_no, raw_line in enumerate(lines, start=1):
        try:
            data = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            errors.append(f"Line {line_no}: invalid JSON ({exc})")
            continue

        idx = data.get("index")
        if idx != expected_index:
            errors.append(f"Line {line_no}: expected index {expected_index}, got {idx}")
        expected_index += 1

        if data.get("prev_record_hash") != prev_hash:
            errors.append(
                f"Line {line_no}: hash chain broken (prev_record_hash={data.get('prev_record_hash')}, "
                f"expected={prev_hash})"
            )

        stored_hash = data.get("record_hash")
        body = {k: v for k, v in data.items() if k != "record_hash"}
        recomputed_hash = _compute_record_hash(body)
        if stored_hash != recomputed_hash:
            errors.append(
                f"Line {line_no}: record_hash tampered (stored={stored_hash}, recomputed={recomputed_hash})"
            )
        prev_hash = str(stored_hash)

        # 1. Verify EIP-712 client voucher signature
        try:
            voucher = CumulativeVoucher(**data["voucher"])
            chain_id = int(data["chain_id"])
            settlement_contract = Web3.to_checksum_address(data["settlement_contract"])
            voucher_signer = Web3.to_checksum_address(
                recover_voucher_signer(voucher, chain_id, settlement_contract)
            )
            voucher_client = Web3.to_checksum_address(voucher.client)
            if voucher_signer != voucher_client:
                errors.append(
                    f"Line {line_no}: voucher signer {voucher_signer} != voucher.client {voucher_client}"
                )
            else:
                verified_vouchers += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Line {line_no}: voucher verification failed ({exc})")
            continue

        # 2. Verify EIP-191 provider receipt signature, output_hash binding, and non-overcharge
        try:
            receipt = MeteredReceipt(**data["receipt"])
            verify_metered_receipt(
                receipt,
                response_json=None,
                expected_provider=voucher.provider,
                expected_client=voucher.client,
                max_call_cost=voucher.max_call_cost,
            )
            if receipt.output_hash != data.get("output_hash"):
                errors.append(
                    f"Line {line_no}: audit output_hash {data.get('output_hash')} != "
                    f"signed receipt output_hash {receipt.output_hash}"
                )
            else:
                verified_receipts += 1
        except ReceiptVerificationError as exc:
            errors.append(f"Line {line_no}: receipt verification failed ({exc})")
            continue

        # 3. Verify channel monotonicity & cumulative authorization solvency
        chan_key = (
            Web3.to_checksum_address(voucher.client),
            Web3.to_checksum_address(voucher.provider),
            voucher.channel_id,
        )
        prev_nonce, prev_metered = channel_state.get(chan_key, (0, 0))
        if voucher.nonce <= prev_nonce:
            errors.append(
                f"Line {line_no}: non-monotonic voucher nonce {voucher.nonce} <= {prev_nonce}"
            )
        new_metered = prev_metered + receipt.actual_cost
        if new_metered > voucher.cumulative_authorized:
            errors.append(
                f"Line {line_no}: cumulative metered {new_metered} > voucher.cumulative_authorized "
                f"{voucher.cumulative_authorized}"
            )
        channel_state[chan_key] = (voucher.nonce, new_metered)
        total_metered += receipt.actual_cost

        # 4. Verify decentralized identity DID syntax (+ on-chain/resolver owner binding if provided)
        did = data.get("agent_did")
        if did:
            seen_dids.add(str(did))
            try:
                parsed = parse_agent_did(str(did))
                if parsed.chain_id != chain_id:
                    errors.append(
                        f"Line {line_no}: DID chain_id {parsed.chain_id} != record chain_id {chain_id}"
                    )
                elif identity_resolver is not None:
                    identity_resolver.verify_provider_identity(
                        str(did), voucher.provider, expected_chain_id=chain_id
                    )
                    verified_identities += 1
                else:
                    verified_identities += 1
            except IdentityVerificationError as exc:
                errors.append(f"Line {line_no}: identity verification failed ({exc})")

    return AuditVerificationReport(
        path=str(ledger_path),
        valid=len(errors) == 0,
        total_records=len(lines),
        verified_vouchers=verified_vouchers,
        verified_receipts=verified_receipts,
        verified_identities=verified_identities,
        total_metered_wei=total_metered,
        unique_dids=sorted(seen_dids),
        errors=errors,
    )


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="amortia-audit",
        description="Cryptographically verify client-side AI agent execution & payment audit ledgers.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    verify_cmd = sub.add_parser("verify", help="Verify a hash-chained JSONL audit ledger.")
    verify_cmd.add_argument("ledger", type=Path, help="Path to JSONL audit ledger file")
    verify_cmd.add_argument(
        "--rpc-url",
        default=None,
        help="Optional L2 JSON-RPC URL to resolve and verify ERC-8004 DID owners on-chain",
    )
    verify_cmd.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_cli_parser().parse_args(argv)
    if args.command == "verify":
        resolver = ERC8004IdentityResolver(rpc_url=args.rpc_url) if args.rpc_url else None
        report = verify_audit_ledger(args.ledger, identity_resolver=resolver)
        if args.as_json:
            print(json.dumps(asdict(report), indent=2))
        else:
            status = "PASS" if report.valid else "FAIL"
            print(
                f"[amortia-audit] {status} | records={report.total_records} | "
                f"vouchers={report.verified_vouchers} | receipts={report.verified_receipts} | "
                f"identities={report.verified_identities} | total_metered_wei={report.total_metered_wei}"
            )
            if report.unique_dids:
                print(f"  DIDs: {', '.join(report.unique_dids)}")
            for err in report.errors:
                print(f"  ERROR: {err}")
        sys.exit(0 if report.valid else 1)


if __name__ == "__main__":
    main()
