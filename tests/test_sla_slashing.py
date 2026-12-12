"""End-to-end SLA Commitment, Optimistic Refutation, and Slashing tests on Anvil."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from eth_account import Account
from test_walking_skeleton import (
    CLIENT1_PK,
    PROVIDER_PK,
    _anvil_binary,
    _find_free_port,
)
from web3 import Web3

from amortia.core.schemas import CumulativeVoucher, DeliveryProof, SLACommitment
from amortia.core.vouchers import (
    decode_sla_header,
    encode_payment_header,
    sign_cumulative_voucher,
    sign_delivery_proof,
    sign_sla_commitment,
)
from amortia.proxy.app import EconProxyState, create_proxy_app
from examples.a2a_specialist_agent.server import create_a2a_agent

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_ARTIFACT = ROOT / "contracts" / "out" / "MockERC8004Registry.sol" / "MockERC8004Registry.json"
ADAPTER_ARTIFACT = ROOT / "contracts" / "out" / "StakeSlashingAdapter.sol" / "StakeSlashingAdapter.json"


def _deploy_contract(
    w3: Web3,
    artifact_path: Path,
    deployer_pk: str,
    *constructor_args: object,
) -> tuple[str, list[dict]]:
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    abi = artifact["abi"]
    bytecode = artifact["bytecode"]["object"]
    deployer = Account.from_key(deployer_pk).address

    contract_cls = w3.eth.contract(abi=abi, bytecode=bytecode)
    tx = contract_cls.constructor(*constructor_args).build_transaction(
        {
            "from": deployer,
            "nonce": w3.eth.get_transaction_count(deployer),
            "gas": 3_000_000,
            "gasPrice": w3.eth.gas_price,
            "chainId": w3.eth.chain_id,
        }
    )
    signed = w3.eth.account.sign_transaction(tx, private_key=deployer_pk)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt.status == 1
    assert receipt.contractAddress is not None
    return Web3.to_checksum_address(receipt.contractAddress), abi


def _send_tx(w3: Web3, fn_call: object, sender_pk: str, value: int = 0) -> dict:
    sender = Account.from_key(sender_pk).address
    tx = fn_call.build_transaction(  # type: ignore[attr-defined]
        {
            "from": sender,
            "value": value,
            "nonce": w3.eth.get_transaction_count(sender),
            "gas": 500_000,
            "gasPrice": w3.eth.gas_price,
            "chainId": w3.eth.chain_id,
        }
    )
    signed = w3.eth.account.sign_transaction(tx, private_key=sender_pk)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt.status == 1
    return dict(receipt)


@pytest.mark.asyncio
async def test_sla_commitment_slashing_and_refutation_on_anvil() -> None:
    assert REGISTRY_ARTIFACT.exists() and ADAPTER_ARTIFACT.exists()

    port = _find_free_port()
    rpc_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [_anvil_binary(), "--port", str(port), "--silent"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=os.environ.copy(),
    )

    try:
        w3 = Web3(Web3.HTTPProvider(rpc_url))
        deadline = time.time() + 10.0
        while time.time() < deadline and not w3.is_connected():
            time.sleep(0.1)
        assert w3.is_connected(), "Anvil failed to start"

        chain_id = w3.eth.chain_id
        provider_addr = Account.from_key(PROVIDER_PK).address
        client_addr = Account.from_key(CLIENT1_PK).address

        reg_addr, reg_abi = _deploy_contract(w3, REGISTRY_ARTIFACT, PROVIDER_PK)
        registry = w3.eth.contract(address=reg_addr, abi=reg_abi)

        min_stake = 10**18
        challenge_window = 120
        slash_bps = 2000  # 20%
        rep_penalty = -100
        challenger_bond = 0  # 0 = bondless mode (v0.5.0 also supports >0 anti-griefing bond)
        adapter_addr, adapter_abi = _deploy_contract(
            w3,
            ADAPTER_ARTIFACT,
            PROVIDER_PK,
            min_stake,
            challenge_window,
            slash_bps,
            rep_penalty,
            reg_addr,
            challenger_bond,
        )
        adapter = w3.eth.contract(address=adapter_addr, abi=adapter_abi)

        # Register agent in MockERC8004Registry and bond 5 ETH stake in StakeSlashingAdapter
        _send_tx(w3, registry.functions.registerAgent("http://provider.local/.well-known/agent.json"), PROVIDER_PK)
        agent_id = 1
        _send_tx(w3, adapter.functions.stake(), PROVIDER_PK, value=5 * 10**18)
        assert adapter.functions.isBonded(provider_addr).call() is True

        # 1. Obtain a live EIP-712 X-SLA-COMMITMENT header straight from amortia.proxy
        proxy_state = EconProxyState(
            upstream_url="http://a2a-up.local",
            provider_private_key=PROVIDER_PK,
            settlement_contract=adapter_addr,
            chain_id=chain_id,
            erc8004_agent_id=agent_id,
            sla_contract=adapter_addr,
            sla_deadline_seconds=10,
        )
        proxy_app = create_proxy_app(
            proxy_state,
            upstream_transport=httpx.ASGITransport(app=create_a2a_agent(name="Bonded Analyst")),
        )
        proxy_transport = httpx.ASGITransport(app=proxy_app)

        now_chain = w3.eth.get_block("latest")["timestamp"]
        voucher = sign_cumulative_voucher(
            CumulativeVoucher(
                client=client_addr,
                provider=provider_addr,
                channel_id=1,
                cumulative_authorized=10**16,
                max_call_cost=10**15,
                nonce=1,
                expiry=now_chain + 3600,
            ),
            private_key=CLIENT1_PK,
            chain_id=chain_id,
            verifying_contract=adapter_addr,
        )
        async with httpx.AsyncClient(transport=proxy_transport) as http_c:
            resp = await http_c.post(
                "http://proxy.local/a2a",
                json={
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tasks/send",
                    "params": {"id": "sla-task-1", "message": {"role": "user", "parts": [{"type": "text", "text": "hello"}]}},
                },
                headers={"X-PAYMENT": encode_payment_header(voucher)},
            )
            assert resp.status_code == 200
            sla_hdr = resp.headers.get("X-SLA-COMMITMENT")
            assert sla_hdr is not None
            live_sla = decode_sla_header(sla_hdr)

        # 2. Test honest refutation: client opens SchemaMismatch challenge on live_sla, provider refutes with client-signed DeliveryProof
        sla_tuple = (
            bytes.fromhex(live_sla.request_id.removeprefix("0x")),
            Web3.to_checksum_address(live_sla.client),
            Web3.to_checksum_address(live_sla.provider),
            live_sla.agent_id,
            live_sla.deadline_ts,
            bytes.fromhex(live_sla.expected_schema_hash.removeprefix("0x")),
        )
        sla_sig_bytes = bytes.fromhex(live_sla.signature.removeprefix("0x"))
        _send_tx(w3, adapter.functions.openSLAChallenge(sla_tuple, sla_sig_bytes, 1), CLIENT1_PK)

        delivery = sign_delivery_proof(
            DeliveryProof(
                request_id=live_sla.request_id,
                client=client_addr,
                provider=provider_addr,
                delivered_at=live_sla.deadline_ts - 1,
                actual_schema_hash=live_sla.expected_schema_hash,
                output_hash="0x" + ("ab" * 32),
            ),
            client_private_key=CLIENT1_PK,
            chain_id=chain_id,
            verifying_contract=adapter_addr,
        )
        delivery_tuple = (
            bytes.fromhex(delivery.request_id.removeprefix("0x")),
            Web3.to_checksum_address(delivery.client),
            Web3.to_checksum_address(delivery.provider),
            delivery.delivered_at,
            bytes.fromhex(delivery.actual_schema_hash.removeprefix("0x")),
            bytes.fromhex(delivery.output_hash.removeprefix("0x")),
        )
        _send_tx(
            w3,
            adapter.functions.refuteChallenge(
                delivery_tuple, bytes.fromhex(delivery.signature.removeprefix("0x"))
            ),
            PROVIDER_PK,
        )
        assert adapter.functions.providerStake(provider_addr).call() == 5 * 10**18

        # 3. Test unrefuted Timeout Slash + 50/50 compensation/burn + ERC-8004 reputation penalty
        latest_ts = w3.eth.get_block("latest")["timestamp"]
        timeout_req_id = "0x" + ("11" * 32)
        timeout_sla = sign_sla_commitment(
            SLACommitment(
                request_id=timeout_req_id,
                client=client_addr,
                provider=provider_addr,
                agent_id=agent_id,
                deadline_ts=latest_ts + 5,
                expected_schema_hash="0x" + ("22" * 32),
            ),
            provider_private_key=PROVIDER_PK,
            chain_id=chain_id,
            verifying_contract=adapter_addr,
        )
        timeout_tuple = (
            bytes.fromhex(timeout_sla.request_id.removeprefix("0x")),
            Web3.to_checksum_address(timeout_sla.client),
            Web3.to_checksum_address(timeout_sla.provider),
            timeout_sla.agent_id,
            timeout_sla.deadline_ts,
            bytes.fromhex(timeout_sla.expected_schema_hash.removeprefix("0x")),
        )

        # Advance Anvil past deadlineTs -> open Timeout challenge (0)
        w3.provider.make_request("evm_increaseTime", [20])
        w3.provider.make_request("evm_mine", [])
        _send_tx(
            w3,
            adapter.functions.openSLAChallenge(
                timeout_tuple, bytes.fromhex(timeout_sla.signature.removeprefix("0x")), 0
            ),
            CLIENT1_PK,
        )

        # Advance past challengeWindow -> finalizeSlash
        burn_addr = adapter.functions.BURN_ADDRESS().call()
        burn_before = w3.eth.get_balance(burn_addr)
        client_before = w3.eth.get_balance(client_addr)

        w3.provider.make_request("evm_increaseTime", [challenge_window + 10])
        w3.provider.make_request("evm_mine", [])
        _send_tx(
            w3,
            adapter.functions.finalizeSlash(bytes.fromhex(timeout_req_id.removeprefix("0x"))),
            PROVIDER_PK,
        )

        # Verify 20% slash of 5 ETH = 1 ETH -> 4 ETH remaining, 0.5 ETH burned, 0.5 ETH to client
        assert adapter.functions.providerStake(provider_addr).call() == 4 * 10**18
        assert w3.eth.get_balance(burn_addr) == burn_before + (5 * 10**17)
        assert w3.eth.get_balance(client_addr) == client_before + (5 * 10**17)

        # Verify MockERC8004Registry logged negative reputation (-100)
        _, _, rep_score, fb_count = registry.functions.agents(agent_id).call()
        assert rep_score == -100
        assert fb_count == 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
