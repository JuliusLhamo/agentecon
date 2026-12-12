"""Unit & integration tests for v0.3.0 production hardening:

1. SQLite WAL voucher persistence across simulated amortia.proxy restarts + uint256 TEXT safety.
2. PostgreSQL VoucherStore SQL parameterization via an in-process DB-API fake.
3. ERC-20 (USDC) TokenCumulativeVoucher EIP-712 signing, verification, and amortia.proxy integration.
4. One-command `amortia-proxy init` scaffolding CLI (ETH/USDC, SQLite/Postgres, overwrite protection).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Self

import httpx
import pytest
from eth_account import Account
from fastapi import FastAPI

from amortia.core.schemas import CumulativeVoucher, TokenCumulativeVoucher
from amortia.core.storage import (
    ChannelLedgerRecord,
    InMemoryVoucherStore,
    PostgresVoucherStore,
    SQLiteVoucherStore,
    create_voucher_store,
)
from amortia.core.vouchers import (
    encode_payment_header,
    recover_token_voucher_signer,
    sign_cumulative_voucher,
    sign_token_cumulative_voucher,
)
from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.proxy.cli import BASE_SEPOLIA_USDC, build_app_from_args, run_init

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
PROVIDER_ADDR = Account.from_key(PROVIDER_PK).address
CLIENT_ADDR = Account.from_key(CLIENT_PK).address
CONTRACT_ADDR = "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
CHAIN_ID = 84532


def _make_stub_mcp_server() -> FastAPI:
    upstream = FastAPI()

    @upstream.post("/mcp")
    async def mcp_call(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id", "1"),
            "result": {"content": [{"type": "text", "text": "ok"}], "meta": {"output_tokens": 20}},
        }

    return upstream


def test_sqlite_voucher_store_persists_uint256_and_survives_reopen(tmp_path: Path) -> None:
    db_file = tmp_path / "nested" / "vouchers.db"
    store1 = create_voucher_store(f"sqlite:///{db_file}")
    assert isinstance(store1, SQLiteVoucherStore)

    # Deliberately exceed signed int64 max (2^63 - 1 = 9.22e18) to verify TEXT uint256 safety
    huge_auth = 25_000 * 10**18
    huge_metered = 12_345 * 10**18
    voucher = sign_cumulative_voucher(
        CumulativeVoucher(
            client=CLIENT_ADDR,
            provider=PROVIDER_ADDR,
            channel_id=42,
            cumulative_authorized=huge_auth,
            max_call_cost=10**15,
            nonce=7,
            expiry=int(time.time()) + 3600,
        ),
        private_key=CLIENT_PK,
        chain_id=CHAIN_ID,
        verifying_contract=CONTRACT_ADDR,
    )
    store1.upsert(
        ChannelLedgerRecord(
            latest_voucher=voucher,
            cumulative_metered_wei=huge_metered,
            last_settled_wei=0,
            token_address="",
        )
    )
    store1.close()

    # Reopen from disk — simulates container restart
    store2 = create_voucher_store(f"sqlite:///{db_file}")
    loaded = store2.get(CLIENT_ADDR, 42)
    assert loaded is not None
    assert loaded.cumulative_metered_wei == huge_metered
    assert loaded.latest_voucher.cumulative_authorized == huge_auth
    assert loaded.latest_voucher.nonce == 7
    assert loaded.latest_voucher.signature == voucher.signature
    assert len(store2.list_pending()) == 1

    store2.mark_settled(CLIENT_ADDR, 42, huge_metered)
    assert store2.list_pending() == []
    reloaded = store2.get(CLIENT_ADDR, 42)
    assert reloaded is not None and reloaded.last_settled_wei == huge_metered
    store2.close()


def test_create_voucher_store_factory_variants(tmp_path: Path) -> None:
    assert isinstance(create_voucher_store(None), InMemoryVoucherStore)
    assert isinstance(create_voucher_store("memory://"), InMemoryVoucherStore)
    mem_sql = create_voucher_store("sqlite:///:memory:")
    assert isinstance(mem_sql, SQLiteVoucherStore)
    mem_sql.close()
    with pytest.raises(ValueError, match="Unsupported AMORTIA_STORAGE_URL"):
        create_voucher_store("ftp://invalid")


class _FakePgCursor:
    def __init__(self, sqlite_conn: Any) -> None:
        self._conn = sqlite_conn
        self._cur = sqlite_conn.cursor()

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        # Translate %s placeholders to ? and EXCLUDED to excluded for SQLite-backed verification
        translated = sql.replace("%s", "?").replace("EXCLUDED.", "excluded.")
        if params is not None:
            self._cur.execute(translated, params)
        else:
            self._cur.execute(translated)

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cur.fetchall()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self._cur.close()


class _FakePgConn:
    def __init__(self) -> None:
        import sqlite3

        self._sqlite = sqlite3.connect(":memory:")

    def cursor(self) -> _FakePgCursor:
        return _FakePgCursor(self._sqlite)

    def commit(self) -> None:
        self._sqlite.commit()

    def close(self) -> None:
        self._sqlite.close()


def test_postgres_voucher_store_upsert_get_and_settle() -> None:
    conn = _FakePgConn()
    store = PostgresVoucherStore("postgresql://fake/db", connection=conn)
    assert store.backend_name == "postgres"

    v = sign_cumulative_voucher(
        CumulativeVoucher(
            client=CLIENT_ADDR,
            provider=PROVIDER_ADDR,
            channel_id=9,
            cumulative_authorized=5_000_000,
            max_call_cost=500_000,
            nonce=3,
            expiry=int(time.time()) + 3600,
        ),
        private_key=CLIENT_PK,
        chain_id=CHAIN_ID,
        verifying_contract=CONTRACT_ADDR,
    )
    store.upsert(
        ChannelLedgerRecord(
            latest_voucher=v,
            cumulative_metered_wei=1_250_000,
            last_settled_wei=0,
            token_address=BASE_SEPOLIA_USDC,
        )
    )
    rec = store.get(CLIENT_ADDR, 9)
    assert rec is not None
    assert rec.cumulative_metered_wei == 1_250_000
    assert rec.token_address == BASE_SEPOLIA_USDC
    assert len(store.list_pending()) == 1

    store.mark_settled(CLIENT_ADDR, 9, 1_250_000)
    assert store.list_pending() == []
    store.close()


@pytest.mark.asyncio
async def test_econ_proxy_survives_restart_with_sqlite_persistence(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'proxy_state.db'}"
    upstream = _make_stub_mcp_server()
    upstream_transport = httpx.ASGITransport(app=upstream)

    state1 = EconProxyState(
        upstream_url="http://upstream",
        provider_private_key=PROVIDER_PK,
        settlement_contract=CONTRACT_ADDR,
        chain_id=CHAIN_ID,
        initial_unit_price_wei=100_000,
        storage_url=db_url,
    )
    app1 = create_proxy_app(state1, upstream_transport=upstream_transport)

    v1 = sign_cumulative_voucher(
        CumulativeVoucher(
            client=CLIENT_ADDR,
            provider=PROVIDER_ADDR,
            channel_id=1,
            cumulative_authorized=1_000_000,
            max_call_cost=500_000,
            nonce=1,
            expiry=int(time.time()) + 3600,
        ),
        private_key=CLIENT_PK,
        chain_id=CHAIN_ID,
        verifying_contract=CONTRACT_ADDR,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app1), base_url="http://proxy"
    ) as client:
        r1 = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": "c1", "method": "tools/call", "params": {"name": "ping"}},
            headers={"X-PAYMENT": encode_payment_header(v1)},
        )
        assert r1.status_code == 200
        status1 = (await client.get("/econ/status")).json()
        assert status1["storage_backend"] == "sqlite"
        assert status1["active_channels"] == 1
        metered_after_call1 = status1["total_metered_wei"]
        assert metered_after_call1 > 0
    state1.store.close()

    # Simulate fresh process restart using the same SQLite DB
    state2 = EconProxyState(
        upstream_url="http://upstream",
        provider_private_key=PROVIDER_PK,
        settlement_contract=CONTRACT_ADDR,
        chain_id=CHAIN_ID,
        initial_unit_price_wei=100_000,
        storage_url=db_url,
    )
    app2 = create_proxy_app(state2, upstream_transport=upstream_transport)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2), base_url="http://proxy"
    ) as client:
        status_restarted = (await client.get("/econ/status")).json()
        assert status_restarted["active_channels"] == 1
        assert status_restarted["total_metered_wei"] == metered_after_call1

        # A stale voucher below prev_metered + max_call_cost must be rejected after restart!
        stale_v = sign_cumulative_voucher(
            CumulativeVoucher(
                client=CLIENT_ADDR,
                provider=PROVIDER_ADDR,
                channel_id=1,
                cumulative_authorized=metered_after_call1,  # too small for another call
                max_call_cost=500_000,
                nonce=2,
                expiry=int(time.time()) + 3600,
            ),
            private_key=CLIENT_PK,
            chain_id=CHAIN_ID,
            verifying_contract=CONTRACT_ADDR,
        )
        r_reject = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": "c2", "method": "tools/call", "params": {"name": "ping"}},
            headers={"X-PAYMENT": encode_payment_header(stale_v)},
        )
        assert r_reject.status_code == 402
    state2.store.close()


@pytest.mark.asyncio
async def test_usdc_token_voucher_signing_and_proxy_acceptance() -> None:
    tv = sign_token_cumulative_voucher(
        TokenCumulativeVoucher(
            client=CLIENT_ADDR,
            provider=PROVIDER_ADDR,
            token=BASE_SEPOLIA_USDC,
            channel_id=5,
            cumulative_authorized=10_000,  # 0.01 USDC (6 decimals)
            max_call_cost=5_000,
            nonce=1,
            expiry=int(time.time()) + 3600,
        ),
        private_key=CLIENT_PK,
        chain_id=CHAIN_ID,
        verifying_contract=CONTRACT_ADDR,
    )
    assert recover_token_voucher_signer(tv, CHAIN_ID, CONTRACT_ADDR) == CLIENT_ADDR

    # Cross-token tampering must recover a different address (rejecting replay)
    tampered = TokenCumulativeVoucher(
        client=tv.client,
        provider=tv.provider,
        token="0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
        channel_id=tv.channel_id,
        cumulative_authorized=tv.cumulative_authorized,
        max_call_cost=tv.max_call_cost,
        nonce=tv.nonce,
        expiry=tv.expiry,
        signature=tv.signature,
    )
    assert recover_token_voucher_signer(tampered, CHAIN_ID, CONTRACT_ADDR) != CLIENT_ADDR

    # Wire check against amortia.proxy configured for Base Sepolia USDC settlement
    upstream = _make_stub_mcp_server()
    state = EconProxyState(
        upstream_url="http://upstream",
        provider_private_key=PROVIDER_PK,
        settlement_contract=CONTRACT_ADDR,
        chain_id=CHAIN_ID,
        initial_unit_price_wei=1_000,
        settlement_token=BASE_SEPOLIA_USDC,
    )
    app = create_proxy_app(state, upstream_transport=httpx.ASGITransport(app=upstream))
    wire_voucher = CumulativeVoucher(
        client=tv.client,
        provider=tv.provider,
        channel_id=tv.channel_id,
        cumulative_authorized=tv.cumulative_authorized,
        max_call_cost=tv.max_call_cost,
        nonce=tv.nonce,
        expiry=tv.expiry,
        signature=tv.signature,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://proxy"
    ) as client:
        health = (await client.get("/healthz")).json()
        assert health["settlement_token"] == BASE_SEPOLIA_USDC

        resp = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": "u1", "method": "tools/call", "params": {"name": "ping"}},
            headers={"X-PAYMENT": encode_payment_header(wire_voucher)},
        )
        assert resp.status_code == 200
        assert "X-PAYMENT-RESPONSE" in resp.headers


def test_econ_proxy_init_scaffolding_and_cli_flags(tmp_path: Path) -> None:
    out_dir = tmp_path / "my-sidecar"
    created = run_init(
        [
            "--target",
            "http://host.docker.internal:9000",
            "--network",
            "base-sepolia",
            "--pricing",
            "amm",
            "--asset",
            "usdc",
            "--storage",
            "sqlite",
            "--port",
            "8095",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert len(created) == 4
    env_text = (out_dir / ".env.amortia").read_text(encoding="utf-8")
    assert "AMORTIA_TARGET=http://host.docker.internal:9000" in env_text
    assert f"AMORTIA_SETTLEMENT_TOKEN={BASE_SEPOLIA_USDC}" in env_text
    assert "AMORTIA_STORAGE_URL=sqlite:////data/vouchers.db" in env_text
    assert "AMORTIA_PRICING=amm" in env_text

    compose_text = (out_dir / "docker-compose.amortia.yml").read_text(encoding="utf-8")
    assert '"8095:8095"' in compose_text
    assert "./data:/data" in compose_text

    # Must refuse overwrite without --force
    with pytest.raises(FileExistsError):
        run_init(["--out-dir", str(out_dir)])

    # Overwrite succeeds with --force and Postgres option adds postgres service
    run_init(["--out-dir", str(out_dir), "--storage", "postgres", "--force"])
    compose_pg = (out_dir / "docker-compose.amortia.yml").read_text(encoding="utf-8")
    assert "postgres:16-alpine" in compose_pg

    # CLI flags propagate storage_url & settlement_token into FastAPI app
    args, _app = build_app_from_args(
        [
            "--target",
            "http://127.0.0.1:8000",
            "--network",
            "base-sepolia",
            "--storage-url",
            f"sqlite:///{tmp_path / 'cli.db'}",
            "--settlement-token",
            BASE_SEPOLIA_USDC,
        ]
    )
    assert args.settlement_token == BASE_SEPOLIA_USDC
    assert args.storage_url.startswith("sqlite:///")
