"""End-to-end Walking Skeleton test:
Unmodified MCP server -> amortia.proxy (live 402 + EIP-1559) -> amortia.router (EIP-712)
-> EscrowBatchSettlement.sol::settleBatch on local Anvil EVM.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from eth_account import Account
from web3 import Web3

from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.router.client import BudgetExceededError, EconomicMCPClient
from examples.mcp_tool_server.server import create_mcp_server

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_PATH = ROOT / "contracts" / "out" / "EscrowBatchSettlement.sol" / "EscrowBatchSettlement.json"

# Standard deterministic Anvil dev private keys (accounts 0, 1, 2)
PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT1_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
CLIENT2_PK = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _anvil_binary() -> str:
    candidate = Path.home() / ".foundry" / "bin" / "anvil"
    if candidate.exists():
        return str(candidate)
    found = shutil.which("anvil")
    if found:
        return found
    raise FileNotFoundError("anvil binary not found")


def _deploy_escrow_contract(w3: Web3, deployer_pk: str) -> tuple[str, list[dict]]:
    artifact = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    abi = artifact["abi"]
    bytecode = artifact["bytecode"]["object"]
    deployer = Account.from_key(deployer_pk).address

    contract_cls = w3.eth.contract(abi=abi, bytecode=bytecode)
    tx = contract_cls.constructor().build_transaction(
        {
            "from": deployer,
            "nonce": w3.eth.get_transaction_count(deployer),
            "gas": 4_000_000,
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


def _deposit_escrow(w3: Web3, contract_addr: str, abi: list[dict], client_pk: str, amount_wei: int) -> None:
    client_addr = Account.from_key(client_pk).address
    contract = w3.eth.contract(address=contract_addr, abi=abi)
    tx = contract.functions.deposit().build_transaction(
        {
            "from": client_addr,
            "value": amount_wei,
            "nonce": w3.eth.get_transaction_count(client_addr),
            "gas": 100_000,
            "gasPrice": w3.eth.gas_price,
            "chainId": w3.eth.chain_id,
        }
    )
    signed = w3.eth.account.sign_transaction(tx, private_key=client_pk)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt.status == 1


@pytest.mark.asyncio
async def test_walking_skeleton_end_to_end_on_anvil() -> None:
    assert ARTIFACT_PATH.exists(), "Run `forge build` in contracts/ before running integration test"

    port = _find_free_port()
    rpc_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [_anvil_binary(), "--port", str(port), "--silent"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=os.environ.copy(),
    )

    try:
        # Wait for Anvil RPC readiness
        w3 = Web3(Web3.HTTPProvider(rpc_url))
        deadline = time.time() + 10.0
        while time.time() < deadline:
            if w3.is_connected():
                break
            time.sleep(0.1)
        assert w3.is_connected(), "Anvil failed to start"

        chain_id = w3.eth.chain_id
        contract_addr, abi = _deploy_escrow_contract(w3, PROVIDER_PK)
        escrow_contract = w3.eth.contract(address=contract_addr, abi=abi)

        deposit_wei = 10**17  # 0.1 ETH test escrow per client
        _deposit_escrow(w3, contract_addr, abi, CLIENT1_PK, deposit_wei)
        _deposit_escrow(w3, contract_addr, abi, CLIENT2_PK, deposit_wei)

        # Wire unmodified MCP server -> amortia.proxy -> amortia.router
        mcp_app = create_mcp_server()
        initial_price_wei = 10**14  # 0.0001 ETH per unit
        proxy_state = EconProxyState(
            upstream_url="http://mcp.local",
            provider_private_key=PROVIDER_PK,
            settlement_contract=contract_addr,
            chain_id=chain_id,
            pricing_mode="eip1559",
            initial_unit_price_wei=initial_price_wei,
            target_utilization=2.0,
            max_capacity=4.0,
            epoch_calls_window=2,
            rpc_url=rpc_url,
        )
        proxy_app = create_proxy_app(
            proxy_state,
            upstream_transport=httpx.ASGITransport(app=mcp_app),
        )
        proxy_transport = httpx.ASGITransport(app=proxy_app)

        # 1. Verify free MCP discovery passes through without payment
        async with httpx.AsyncClient(transport=proxy_transport) as raw_client:
            disc = await raw_client.post(
                "http://proxy.local/mcp",
                json={"jsonrpc": "2.0", "id": 0, "method": "tools/list"},
            )
            assert disc.status_code == 200
            tool_names = [t["name"] for t in disc.json()["result"]["tools"]]
            assert "compute_digest" in tool_names

        # 2. Client 1 and Client 2 execute multiple metered MCP calls behind amortia.proxy
        client1 = EconomicMCPClient(
            private_key=CLIENT1_PK,
            budget_wei=10**16,
            max_units_per_call=5,
            transport=proxy_transport,
        )
        client2 = EconomicMCPClient(
            private_key=CLIENT2_PK,
            budget_wei=10**16,
            max_units_per_call=5,
            transport=proxy_transport,
        )

        res1, rec1 = await client1.call_tool(
            "http://proxy.local", "compute_digest", {"text": "uzh-blockchain-ai"}, request_id=1
        )
        assert res1["result"]["content"][0]["text"].startswith("sha256:")
        assert rec1.actual_cost >= initial_price_wei

        res2, rec2 = await client2.call_tool(
            "http://proxy.local", "summarize_stub", {"text": "dynamic fee markets for ai agents"}, request_id=2
        )
        assert "dynamic fee markets" in res2["result"]["content"][0]["text"]
        assert rec2.actual_cost >= initial_price_wei

        # After 2 calls (epoch_calls_window=2) at utilization 4.0 > target 2.0, EIP-1559 escalates base fee!
        assert proxy_state.current_unit_price_wei() > initial_price_wei

        # Client 1 makes a second call; cached quote is now stale -> automatic 402 re-quote & EIP-712 re-sign!
        res3, rec3 = await client1.call_tool(
            "http://proxy.local", "compute_digest", {"text": "epoch-two-escalated"}, request_id=3
        )
        assert res3["result"]["content"][0]["text"].startswith("sha256:")
        assert rec3.actual_cost > initial_price_wei

        # 3. Verify client budget cap triggers cleanly without hitting the upstream tool
        broke_client = EconomicMCPClient(
            private_key=CLIENT2_PK,
            budget_wei=1,  # far below current unit price
            transport=proxy_transport,
        )
        with pytest.raises(BudgetExceededError):
            await broke_client.call_tool("http://proxy.local", "compute_digest", {"text": "too-expensive"})

        # 4. Trigger batched on-chain settlement on Anvil (2 channels settled in 1 tx!)
        provider_addr = Account.from_key(PROVIDER_PK).address
        client1_addr = Account.from_key(CLIENT1_PK).address
        client2_addr = Account.from_key(CLIENT2_PK).address
        provider_bal_before = w3.eth.get_balance(provider_addr)

        async with httpx.AsyncClient(transport=proxy_transport) as admin_client:
            settle_resp = await admin_client.post("http://proxy.local/admin/settle")
            assert settle_resp.status_code == 200
            settle_data = settle_resp.json()

        assert settle_data["settled"] is True
        assert settle_data["channels_settled"] == 2
        expected_total_delta = client1.total_spent_wei + client2.total_spent_wei
        assert settle_data["delta_wei"] == expected_total_delta
        assert settle_data["gas_used"] > 0

        # 5. Verify exact on-chain escrow debits, Pull-Over-Push provider credit, and solvency
        assert escrow_contract.functions.escrowBalance(client1_addr).call() == deposit_wei - client1.total_spent_wei
        assert escrow_contract.functions.escrowBalance(client2_addr).call() == deposit_wei - client2.total_spent_wei
        assert escrow_contract.functions.providerBalance(provider_addr).call() == expected_total_delta
        assert w3.eth.get_balance(contract_addr) == escrow_contract.functions.totalLiabilities().call()

        c1_key = escrow_contract.functions.channelKey(
            client1_addr, provider_addr, client1.default_channel_id
        ).call()
        c2_key = escrow_contract.functions.channelKey(
            client2_addr, provider_addr, client2.default_channel_id
        ).call()
        assert escrow_contract.functions.settledAmount(c1_key).call() == client1.total_spent_wei
        assert escrow_contract.functions.settledAmount(c2_key).call() == client2.total_spent_wei

        # Provider pulls settled revenue via claimAllRevenue() and verifies exact ETH balance
        settle_receipt = w3.eth.get_transaction_receipt(settle_data["tx_hash"])
        settle_gas_cost = settle_receipt.gasUsed * settle_receipt.effectiveGasPrice

        claim_tx = escrow_contract.functions.claimAllRevenue().build_transaction(
            {
                "from": provider_addr,
                "nonce": w3.eth.get_transaction_count(provider_addr),
                "gas": 100_000,
                "gasPrice": w3.eth.gas_price,
                "chainId": chain_id,
            }
        )
        signed_claim = w3.eth.account.sign_transaction(claim_tx, private_key=PROVIDER_PK)
        claim_hash = w3.eth.send_raw_transaction(signed_claim.raw_transaction)
        claim_receipt = w3.eth.wait_for_transaction_receipt(claim_hash)
        assert claim_receipt.status == 1
        claim_gas_cost = claim_receipt.gasUsed * claim_receipt.effectiveGasPrice

        assert escrow_contract.functions.providerBalance(provider_addr).call() == 0
        assert w3.eth.get_balance(contract_addr) == escrow_contract.functions.totalLiabilities().call()
        assert (
            w3.eth.get_balance(provider_addr)
            == provider_bal_before + expected_total_delta - settle_gas_cost - claim_gas_cost
        )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
