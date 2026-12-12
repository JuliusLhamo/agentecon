"""Tests for W3C DID + ERC-8004 identity verification, receipt audit, and JSONL audit CLI."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from eth_account import Account
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from amortia.core.audit import main as audit_cli_main
from amortia.core.audit import verify_audit_ledger
from amortia.core.identity import (
    BASE_SEPOLIA_ERC8004_REGISTRY,
    ERC8004IdentityResolver,
    IdentityVerificationError,
    build_did_document,
    format_agent_did,
    parse_agent_did,
)
from amortia.core.schemas import MeteredReceipt
from amortia.core.vouchers import (
    ReceiptVerificationError,
    compute_canonical_json_hash,
    sign_metered_receipt,
    verify_metered_receipt,
)
from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.router.client import EconomicMCPClient
from amortia.router.router import MultiProviderA2ARouter

CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
PROVIDER_A_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
PROVIDER_B_PK = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"
SETTLEMENT_CONTRACT = "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
CHAIN_ID = 84532


def _make_dummy_upstream(agent_name: str = "Audited-Agent") -> FastAPI:
    app = FastAPI()

    @app.get("/.well-known/agent.json")
    async def card() -> dict:
        return {"name": agent_name, "protocolVersion": "0.2.0"}

    @app.post("/mcp")
    async def mcp(body: dict) -> JSONResponse:
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": body.get("id", 1),
                "result": {"answer": "verified", "usage": {"output_tokens": 20}},
            }
        )

    @app.post("/a2a")
    async def a2a(body: dict) -> JSONResponse:
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": body.get("id", 1),
                "result": {"status": "completed", "metadata": {"output_tokens": 20}},
            }
        )

    return app


def test_did_format_parse_and_document() -> None:
    did = format_agent_did(CHAIN_ID, BASE_SEPOLIA_ERC8004_REGISTRY, 7)
    assert did == f"did:erc8004:84532:{BASE_SEPOLIA_ERC8004_REGISTRY}:7"
    parsed = parse_agent_did(did)
    assert parsed.chain_id == 84532
    assert parsed.registry_address == BASE_SEPOLIA_ERC8004_REGISTRY
    assert parsed.agent_id == 7

    owner = Account.from_key(PROVIDER_A_PK).address
    doc = build_did_document(did, owner, service_endpoint="http://agent.local")
    assert doc["id"] == did
    assert doc["controller"] == f"did:pkh:eip155:84532:{owner}"
    assert doc["verificationMethod"][0]["blockchainAccountId"] == f"eip155:84532:{owner}"

    with pytest.raises(IdentityVerificationError):
        parse_agent_did("did:web:example.com")


def test_receipt_verification_catches_tampering_and_overcharge() -> None:
    provider_addr = Account.from_key(PROVIDER_A_PK).address
    client_addr = Account.from_key(CLIENT_PK).address
    resp_json = {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
    out_hash = compute_canonical_json_hash(resp_json)

    receipt = sign_metered_receipt(
        MeteredReceipt(
            request_id="1",
            client=client_addr,
            provider=provider_addr,
            actual_cost=200,
            completed_at=1700000000,
            output_hash=out_hash,
        ),
        PROVIDER_A_PK,
    )
    assert (
        verify_metered_receipt(
            receipt,
            response_json=resp_json,
            expected_provider=provider_addr,
            expected_client=client_addr,
            max_call_cost=500,
        )
        == provider_addr
    )

    # Tampered response body -> output_hash mismatch
    with pytest.raises(ReceiptVerificationError, match="output_hash mismatch"):
        verify_metered_receipt(
            receipt,
            response_json={"jsonrpc": "2.0", "id": 1, "result": {"ok": False}},
            expected_provider=provider_addr,
        )

    # Overcharge beyond max_call_cost
    with pytest.raises(ReceiptVerificationError, match="overcharged"):
        verify_metered_receipt(receipt, response_json=resp_json, max_call_cost=100)

    # Wrong expected provider (impersonation)
    wrong_provider = Account.from_key(PROVIDER_B_PK).address
    with pytest.raises(ReceiptVerificationError, match="expected provider"):
        verify_metered_receipt(receipt, response_json=resp_json, expected_provider=wrong_provider)


async def test_proxy_did_endpoint_and_mcp_audit_ledger(tmp_path: Path) -> None:
    upstream = _make_dummy_upstream("MCP-Audited")
    state = EconProxyState(
        upstream_url="http://upstream.test",
        provider_private_key=PROVIDER_A_PK,
        settlement_contract=SETTLEMENT_CONTRACT,
        chain_id=CHAIN_ID,
        erc8004_agent_id=3,
        erc8004_registry=BASE_SEPOLIA_ERC8004_REGISTRY,
    )
    proxy_app = create_proxy_app(state, upstream_transport=httpx.ASGITransport(app=upstream))
    proxy_transport = httpx.ASGITransport(app=proxy_app)

    # Check /.well-known/did.json
    async with httpx.AsyncClient(transport=proxy_transport) as http:
        did_resp = await http.get("http://proxy.test/.well-known/did.json")
        assert did_resp.status_code == 200
        did_doc = did_resp.json()
        assert did_doc["id"] == state.agent_did

    # Build ERC-8004 resolver registering the genuine owner
    resolver = ERC8004IdentityResolver()
    resolver.register_static(state.agent_did, state.provider_address, reputation_score=50)

    ledger_path = tmp_path / "mcp_audit.jsonl"
    client = EconomicMCPClient(
        private_key=CLIENT_PK,
        budget_wei=10**18,
        transport=proxy_transport,
        verify_receipts=True,
        identity_resolver=resolver,
        audit_log_path=ledger_path,
    )

    body1, rec1 = await client.call_tool("http://proxy.test", "rag_query", {"q": "l2"}, request_id=1)
    _body2, rec2 = await client.call_tool("http://proxy.test", "rag_query", {"q": "did"}, request_id=2)
    assert body1["result"]["answer"] == "verified"
    assert rec1.actual_cost > 0 and rec2.actual_cost > 0

    report = verify_audit_ledger(ledger_path, identity_resolver=resolver)
    assert report.valid is True
    assert report.total_records == 2
    assert report.verified_vouchers == 2
    assert report.verified_receipts == 2
    assert report.verified_identities == 2
    assert report.total_metered_wei == rec1.actual_cost + rec2.actual_cost
    assert report.unique_dids == [state.agent_did]

    # CLI exit code 0 on valid ledger
    with pytest.raises(SystemExit) as ok_exit:
        audit_cli_main(["verify", str(ledger_path)])
    assert ok_exit.value.code == 0

    # Tamper line 1 actual_cost in ledger -> must fail verification + CLI exit 1
    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["receipt"]["actual_cost"] += 1
    lines[0] = json.dumps(tampered, sort_keys=True)
    tampered_path = tmp_path / "tampered.jsonl"
    tampered_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    bad_report = verify_audit_ledger(tampered_path, identity_resolver=resolver)
    assert bad_report.valid is False
    assert any("tampered" in e or "receipt verification failed" in e for e in bad_report.errors)

    with pytest.raises(SystemExit) as bad_exit:
        audit_cli_main(["verify", str(tampered_path)])
    assert bad_exit.value.code == 1


async def test_a2a_router_filters_spoofed_did_and_logs_audit(tmp_path: Path) -> None:
    up_good = _make_dummy_upstream("Verified-A2A")
    up_spoof = _make_dummy_upstream("Spoofed-A2A")

    # Good provider owns agent_id=1
    state_good = EconProxyState(
        upstream_url="http://up-good.test",
        provider_private_key=PROVIDER_A_PK,
        settlement_contract=SETTLEMENT_CONTRACT,
        chain_id=CHAIN_ID,
        erc8004_agent_id=1,
        initial_unit_price_wei=2 * 10**14,
    )
    # Spoofed provider claims cheaper price & agent_id=2, but ERC-8004 says PROVIDER_A owns agent_id=2!
    state_spoof = EconProxyState(
        upstream_url="http://up-spoof.test",
        provider_private_key=PROVIDER_B_PK,
        settlement_contract=SETTLEMENT_CONTRACT,
        chain_id=CHAIN_ID,
        erc8004_agent_id=2,
        initial_unit_price_wei=5 * 10**13,
    )

    app_good = create_proxy_app(state_good, upstream_transport=httpx.ASGITransport(app=up_good))
    app_spoof = create_proxy_app(state_spoof, upstream_transport=httpx.ASGITransport(app=up_spoof))

    resolver = ERC8004IdentityResolver()
    resolver.register_static(state_good.agent_did, state_good.provider_address, reputation_score=10)
    # Deliberately bind agent_id=2 to PROVIDER_A instead of PROVIDER_B to simulate DID spoofing
    resolver.register_static(state_spoof.agent_did, state_good.provider_address, reputation_score=10)

    ledger_path = tmp_path / "a2a_audit.jsonl"
    router = MultiProviderA2ARouter(
        private_key=CLIENT_PK,
        provider_urls=["http://good.test", "http://spoof.test"],
        budget_wei=10**18,
        transports={
            "http://good.test": httpx.ASGITransport(app=app_good),
            "http://spoof.test": httpx.ASGITransport(app=app_spoof),
        },
        verify_receipts=True,
        identity_resolver=resolver,
        audit_log_path=ledger_path,
    )

    discovered = await router.discover_providers()
    assert [p.base_url for p in discovered] == ["http://good.test"]

    selected, resp_json, receipt = await router.send_a2a_task(
        task_id="audit-1",
        text="check liquidity",
        alpha_urgency_wei_per_s=1e14,
        gamma_risk_wei=1e14,
    )
    assert selected == "http://good.test"
    assert resp_json["result"]["status"] == "completed"
    assert receipt.provider == state_good.provider_address

    report = verify_audit_ledger(ledger_path, identity_resolver=resolver)
    assert report.valid is True
    assert report.total_records == 1
    assert report.verified_identities == 1
