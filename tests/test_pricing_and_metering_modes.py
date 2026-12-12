"""End-to-end tests for composable PricingEngine & MeteringSchedule modes.

Covers:
  - FixedPricingEngine (`fixed`) + `per_call`
  - TieredPricingEngine (`tiered`: freemium quota, volume discounts, progressive surge, per-client vs global)
  - Per-tool pricing (`per_tool`: fixed overrides + multipliers composed with `eip1559`)
  - Asymmetric token metering (`token_asymmetric`: input/output/cached weights, OpenAI/Anthropic formats, fallback)
  - CLI & `AMORTIA_*` env var configuration + offline `verify_audit_ledger` integrity
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from amortia import (
    AsyncPriorityGate,
    EconomicMCPClient,
    FixedPricingEngine,
    LatencyPIDController,
    MeteringSchedule,
    PriceTier,
    PriorityLaneController,
    TieredPricingEngine,
    parse_price_tiers,
    parse_priority_lanes,
    parse_tool_map,
    verify_audit_ledger,
    wrap_asgi_app,
)
from amortia.proxy.cli import build_app_from_args

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT_A_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
CLIENT_B_PK = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"


def _make_upstream_mcp_app() -> FastAPI:
    """Unmodified FastAPI MCP server exposing heterogeneous tools + token usage metadata."""
    app = FastAPI()

    @app.post("/mcp")
    async def handle_mcp(req: Request) -> dict[str, Any]:
        body = await req.json()
        req_id = body.get("id", 1)
        params = body.get("params") or {}
        tool = str(params.get("name", ""))
        args = params.get("arguments") or {}

        if tool == "openai_llm":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": "Synthesized answer"}],
                    "usage": {
                        "prompt_tokens": int(args.get("prompt_tokens", 1000)),
                        "completion_tokens": int(args.get("completion_tokens", 500)),
                        "prompt_tokens_details": {
                            "cached_tokens": int(args.get("cached_tokens", 400)),
                        },
                    },
                },
            }
        if tool == "anthropic_llm":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": "Claude-formatted output"}],
                    "usage": {
                        "input_tokens": int(args.get("input_tokens", 800)),
                        "output_tokens": int(args.get("output_tokens", 200)),
                        "cache_read_input_tokens": int(args.get("cached_tokens", 200)),
                    },
                },
            }
        if tool == "plain_tool":
            # No usage block at all — tests deterministic fallback estimation
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(args.get("payload", "hello world")) * 20}]
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": f"ok:{tool}"}],
                "meta": {"output_tokens": int(args.get("output_tokens", 250))},
            },
        }

    return app


def test_parse_price_tiers_and_tool_maps() -> None:
    tiers = parse_price_tiers("100:0, 1000:500, *:200")
    assert tiers == [
        PriceTier(up_to_calls=100, unit_price=0.0),
        PriceTier(up_to_calls=1000, unit_price=500.0),
        PriceTier(up_to_calls=None, unit_price=200.0),
    ]
    json_tiers = parse_price_tiers('[{"up_to": 5, "price": 10}, {"up_to": null, "price": 50}]')
    assert len(json_tiers) == 2 and json_tiers[1].up_to_calls is None

    mults = parse_tool_map("search=0.5, deep_audit=10")
    assert mults == {"search": 0.5, "deep_audit": 10.0}
    prices = parse_tool_map('{"search": 500, "deep_audit": 15000}', as_int=True)
    assert prices == {"search": 500, "deep_audit": 15000}

    with pytest.raises(ValueError, match="strictly greater"):
        parse_price_tiers("100:10,50:20")
    with pytest.raises(ValueError, match="final bracket"):
        parse_price_tiers("*:10,100:20")


@pytest.mark.asyncio
async def test_fixed_pricing_per_call_stays_constant_across_epochs(tmp_path: Path) -> None:
    upstream = _make_upstream_mcp_app()
    wrapped = wrap_asgi_app(
        upstream,
        provider_private_key=PROVIDER_PK,
        pricing_mode="fixed",
        metering_mode="per_call",
        initial_unit_price_wei=2_500,
        epoch_calls_window=2,
    )
    ledger_path = tmp_path / "fixed_audit.jsonl"
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=2,
        transport=httpx.ASGITransport(app=wrapped),
        audit_log_path=ledger_path,
    )

    # Even with wildly varying output_tokens and crossing multiple epoch windows,
    # fixed + per_call charges exact constant 2_500 wei every time.
    for i, out_tok in enumerate((10, 500, 5000, 1, 900, 42), start=1):
        resp, receipt = await client.call_tool(
            "http://amortia.local",
            "search_docs",
            {"output_tokens": out_tok},
            request_id=i,
        )
        assert resp["result"]["content"][0]["text"] == "ok:search_docs"
        assert receipt.actual_cost == 2_500

    assert client.total_spent_wei == 6 * 2_500
    assert isinstance(wrapped.state.econ_state.pricing_engine, FixedPricingEngine)
    assert wrapped.state.econ_state.current_unit_price_wei() == 2_500

    report = verify_audit_ledger(ledger_path)
    assert report.valid and report.total_records == 6 and report.total_metered_wei == 15_000


@pytest.mark.asyncio
async def test_tiered_pricing_freemium_surge_and_per_client_isolation(tmp_path: Path) -> None:
    upstream = _make_upstream_mcp_app()
    # Calls 1-2: FREE (0 wei), Calls 3-4: 500 wei, Calls 5+: 2000 wei (progressive surge)
    wrapped = wrap_asgi_app(
        upstream,
        provider_private_key=PROVIDER_PK,
        pricing_mode="tiered",
        tiers="2:0,4:500,*:2000",
        tier_scope="per_client",
        metering_mode="per_call",
    )
    assert isinstance(wrapped.state.econ_state.pricing_engine, TieredPricingEngine)
    transport = httpx.ASGITransport(app=wrapped)
    ledger_a = tmp_path / "client_a.jsonl"

    client_a = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=50_000,
        max_units_per_call=1,
        transport=transport,
        audit_log_path=ledger_a,
    )
    costs_a = []
    for i in range(1, 7):
        _, rec = await client_a.call_tool("http://amortia.local", "lookup", {}, request_id=i)
        costs_a.append(rec.actual_cost)

    # Exact progression across all 3 brackets including 0-wei free quota!
    assert costs_a == [0, 0, 500, 500, 2000, 2000]
    assert verify_audit_ledger(ledger_a).valid

    # Separate Client B gets its own fresh per-client free quota!
    client_b = EconomicMCPClient(CLIENT_B_PK, budget_wei=50_000, max_units_per_call=1, transport=transport)
    _, rec_b1 = await client_b.call_tool("http://amortia.local", "lookup", {}, request_id=1)
    _, rec_b2 = await client_b.call_tool("http://amortia.local", "lookup", {}, request_id=2)
    _, rec_b3 = await client_b.call_tool("http://amortia.local", "lookup", {}, request_id=3)
    assert [rec_b1.actual_cost, rec_b2.actual_cost, rec_b3.actual_cost] == [0, 0, 500]


@pytest.mark.asyncio
async def test_per_tool_fixed_prices_and_dynamic_composition() -> None:
    upstream = _make_upstream_mcp_app()
    wrapped = wrap_asgi_app(
        upstream,
        provider_private_key=PROVIDER_PK,
        pricing_mode="fixed",
        metering_mode="per_tool",
        initial_unit_price_wei=1_000,
        tool_fixed_prices={"search_docs": 500, "run_sql": 4_000, "deep_audit": 15_000},
    )
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=1,
        transport=httpx.ASGITransport(app=wrapped),
    )

    _, r1 = await client.call_tool("http://amortia.local", "search_docs", {}, request_id=1)
    _, r2 = await client.call_tool("http://amortia.local", "run_sql", {}, request_id=2)
    _, r3 = await client.call_tool("http://amortia.local", "deep_audit", {}, request_id=3)
    _, r4 = await client.call_tool("http://amortia.local", "unlisted_tool", {}, request_id=4)

    assert r1.actual_cost == 500
    assert r2.actual_cost == 4_000
    assert r3.actual_cost == 15_000
    assert r4.actual_cost == 1_000  # falls back cleanly to base unit price

    # Now compose EIP-1559 dynamic pricing + per-tool multipliers!
    # max_capacity=4.0 -> target_utilization=2.0; 2 calls * 2.0 = 4.0 -> +12.5% base_fee escalation!
    composed = wrap_asgi_app(
        upstream,
        provider_private_key=PROVIDER_PK,
        pricing_mode="eip1559",
        metering_mode="per_call",
        initial_unit_price_wei=1_000,
        max_capacity=4.0,
        epoch_calls_window=2,
        tool_multipliers={"cheap": 1.0, "heavy": 5.0},
    )
    client2 = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=500_000,
        max_units_per_call=2,
        transport=httpx.ASGITransport(app=composed),
    )
    _, c1 = await client2.call_tool("http://amortia.local", "cheap", {}, request_id=1)
    _, c2 = await client2.call_tool("http://amortia.local", "heavy", {}, request_id=2)
    # Epoch stepped after 2 calls -> base_fee escalated 1_000 -> 1_125; heavy stays 5x -> 5_625
    _, c3 = await client2.call_tool("http://amortia.local", "heavy", {}, request_id=3)

    assert c1.actual_cost == 1_000
    assert c2.actual_cost == 5_000
    assert c3.actual_cost == 5_625


@pytest.mark.asyncio
async def test_token_asymmetric_metering_openai_anthropic_and_fallback() -> None:
    upstream = _make_upstream_mcp_app()
    wrapped = wrap_asgi_app(
        upstream,
        provider_private_key=PROVIDER_PK,
        pricing_mode="fixed",
        metering_mode="token_asymmetric",
        initial_unit_price_wei=1_000,  # 1,000 wei per 1,000 weighted tokens -> 1 wei per weighted token
        input_token_weight=1.0,
        output_token_weight=4.0,
        cached_token_weight=0.25,
        tokens_per_unit=1000,
    )
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=10,
        transport=httpx.ASGITransport(app=wrapped),
    )

    # OpenAI format: 600 uncached in (600) + 400 cached (100) + 500 out*4 (2000) = 2700 weighted tokens -> 2700 wei
    _, r_oa = await client.call_tool(
        "http://amortia.local",
        "openai_llm",
        {"prompt_tokens": 1000, "completion_tokens": 500, "cached_tokens": 400},
        request_id=1,
    )
    assert r_oa.actual_cost == 2_700

    # Anthropic format: 600 uncached in (600) + 200 cached (50) + 200 out*4 (800) = 1450 weighted tokens -> 1450 wei
    _, r_an = await client.call_tool(
        "http://amortia.local",
        "anthropic_llm",
        {"input_tokens": 800, "output_tokens": 200, "cached_tokens": 200},
        request_id=2,
    )
    assert r_an.actual_cost == 1_450

    # Unmodified upstream with NO usage block -> deterministic char/4 fallback estimation works (> 0)
    _, r_plain = await client.call_tool(
        "http://amortia.local",
        "plain_tool",
        {"payload": "deterministic metering check "},
        request_id=3,
    )
    assert r_plain.actual_cost > 0


@pytest.mark.asyncio
async def test_cli_flags_and_env_vars_configure_pricing_and_metering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AMORTIA_TARGET", "http://127.0.0.1:9999")
    monkeypatch.setenv("AMORTIA_PRICING", "tiered")
    monkeypatch.setenv("AMORTIA_TIERS", "10:0,100:500,*:200")
    monkeypatch.setenv("AMORTIA_TIER_SCOPE", "global")
    monkeypatch.setenv("AMORTIA_METERING", "token_asymmetric")
    monkeypatch.setenv("AMORTIA_TOOL_MULTIPLIERS", "deep_audit=3.0")
    monkeypatch.setenv("AMORTIA_OUTPUT_TOKEN_WEIGHT", "5.0")

    args, app = build_app_from_args([])
    assert args.pricing == "tiered"
    assert args.metering == "token_asymmetric"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        hz = (await client.get("/healthz")).json()
        assert hz["pricing_mode"] == "tiered"
        assert hz["metering_mode"] == "token_asymmetric"
        assert hz["unit_price_wei"] == 0  # Tier 1 is free quota!

        st = (await client.get("/econ/status")).json()
        assert st["tier_info"]["tier_scope"] == "global"
        assert st["tool_multipliers"] == {"deep_audit": 3.0}
        assert st["token_rates"]["output_weight"] == 5.0

    # Direct MeteringSchedule sanity check
    sched = MeteringSchedule(mode="per_tool", tool_fixed_prices={"x": 777})
    assert sched.effective_unit_price_wei(100, "x") == 777


def test_latency_pid_controller_escalation_clamping_and_recovery() -> None:
    pid = LatencyPIDController(
        base_fee=1_000.0,
        target_latency_ms=100.0,
        kp=0.25,
        ki=0.05,
        kd=0.08,
        window_size=6,
        max_step_fraction=0.25,
        min_fee=200.0,
        max_fee=10_000.0,
    )
    # Severe latency spike (400 ms vs 100 ms SLA) escalates price, clamped to <= +25% per step
    p1 = pid.observe_latency(400.0)
    assert 1_000.0 < p1 <= 1_250.0
    for _ in range(5):
        p_hi = pid.observe_latency(400.0)
    assert p_hi > p1

    # Once latency recovers well below target (20 ms), p95 window flushes and price decays smoothly
    p_after = p_hi
    for _ in range(12):
        p_after = pid.observe_latency(20.0)
    assert p_after < p_hi
    assert p_after >= 200.0


def test_latency_pid_v041_velocity_pi_epoch_and_zero_traffic_idle_decay() -> None:
    """Verify TN-05 Proposition 1 fixes: ki=0 velocity-form PI, fixed-cadence epochs, idle decay."""
    now = [100.0]
    pid = LatencyPIDController(
        base_fee=1_000.0,
        target_latency_ms=1_000.0,
        epoch_seconds=1.0,
        idle_decay_frac=0.15,
        headroom_ratio=0.75,
        min_fee=500.0,
        max_fee=10_000.0,
        clock=lambda: now[0],
    )
    # Defaults match TN-05 velocity-form log-price PI (ki=0 avoids multiplicative double-integrator lag)
    assert pid.ki == 0.0 and pid.kp == 0.14 and pid.kd == 0.28
    assert pid.control_target_ms == 750.0

    # Within a single 1.0s epoch, burst of 15 heavy completions buffers WITHOUT compounding price 15x!
    for _ in range(15):
        p = pid.observe_latency(2_500.0)
    assert p == 1_000.0  # epoch hasn't elapsed yet -> no per-call burst freeze!

    # Advancing wall clock by 1.0s triggers exactly one bounded epoch step (<= +25%)
    now[0] += 1.0
    p_step1 = pid.quote_unit_price()
    assert 1_000.0 < p_step1 <= 1_250.0
    assert pid.metadata()["integral"] == 0.0

    # Push price up via explicit step_epoch() calls during sustained saturation
    for _ in range(6):
        for _ in range(10):
            pid.observe_latency(3_000.0)
        p_peak = pid.step_epoch()
    assert p_peak > 3_000.0

    # Now traffic drops to ZERO (zero-traffic freeze scenario): quote_unit_price() after 12 idle seconds
    # must smoothly decay base_fee back down toward min_fee even with ZERO incoming completions!
    now[0] += 12.0
    p_recovered = pid.quote_unit_price()
    assert p_recovered < p_peak * 0.25
    assert p_recovered >= 500.0
    assert pid.metadata()["samples"] == 0


@pytest.mark.asyncio
async def test_latency_pid_cli_v041_defaults_and_env_wiring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AMORTIA_TARGET", "http://127.0.0.1:9999")
    monkeypatch.setenv("AMORTIA_PRICING", "latency_pid")
    monkeypatch.setenv("AMORTIA_TARGET_LATENCY_MS", "1000")
    args, app = build_app_from_args([])
    assert args.pid_kp == 0.14 and args.pid_ki == 0.0 and args.pid_kd == 0.28
    assert args.pid_epoch_seconds == 1.0
    assert args.pid_idle_decay == 0.15
    assert args.pid_headroom == 0.75

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        st = (await http.get("/econ/status")).json()
        info = st["pid_info"]
        assert info["target_latency_ms"] == 1000.0
        assert info["control_target_ms"] == 750.0
        assert info["ki"] == 0.0
        assert info["epoch_seconds"] == 1.0
        assert info["idle_decay_frac"] == 0.15


@pytest.mark.asyncio
async def test_latency_pid_end_to_end_escalates_on_slow_upstream() -> None:
    slow_app = FastAPI()

    @slow_app.post("/mcp")
    async def handle_slow(req: Request) -> dict[str, Any]:
        body = await req.json()
        await asyncio.sleep(0.05)  # 50 ms > 10 ms target SLA
        return {
            "jsonrpc": "2.0",
            "id": body.get("id", 1),
            "result": {"content": [{"type": "text", "text": "heavy reasoning done"}]},
        }

    wrapped = wrap_asgi_app(
        slow_app,
        provider_private_key=PROVIDER_PK,
        pricing_mode="latency_pid",
        metering_mode="per_call",
        initial_unit_price_wei=1_000,
        target_latency_ms=10.0,
        pid_kp=0.30,
        pid_ki=0.05,
        pid_kd=0.05,
        pid_window=5,
    )
    assert isinstance(wrapped.state.econ_state.pricing_engine, LatencyPIDController)

    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=3,
        transport=httpx.ASGITransport(app=wrapped),
    )
    _, r1 = await client.call_tool("http://amortia.local", "reason", {}, request_id=1)
    _, r2 = await client.call_tool("http://amortia.local", "reason", {}, request_id=2)
    _, r3 = await client.call_tool("http://amortia.local", "reason", {}, request_id=3)

    assert r1.actual_cost == 1_000
    assert r2.actual_cost > r1.actual_cost
    assert r3.actual_cost > r2.actual_cost

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=wrapped), base_url="http://test"
    ) as http:
        st = (await http.get("/econ/status")).json()
        assert st["pricing_mode"] == "latency_pid"
        assert st["pid_info"]["tail_latency_ms"] >= 40.0
        assert st["pid_info"]["samples"] == 3


@pytest.mark.asyncio
async def test_cost_plus_metering_header_json_and_model_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wrapper_app = FastAPI()

    @wrapper_app.post("/mcp")
    async def handle_wrapper(req: Request) -> JSONResponse:
        body = await req.json()
        tool = str((body.get("params") or {}).get("name", ""))
        req_id = body.get("id", 1)

        if tool == "header_priced":
            return JSONResponse(
                content={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": "alchemy-data"}]},
                },
                headers={"X-Upstream-Cost-Usd": "0.0050"},  # 5,000 micro-USDC
            )
        if tool == "json_priced":
            return JSONResponse(
                content={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": "snowflake-query"}],
                        "meta": {"cost_usd": 0.0100},  # 10,000 micro-USDC
                    },
                }
            )
        # Model + token usage fallback: gpt-4o-mini ($0.15/1M in, $0.60/1M out)
        # 2000 in -> $0.0003; 1000 out -> $0.0006; total = $0.0009 = 900 micro-USDC
        return JSONResponse(
            content={
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "model": "gpt-4o-mini-2026-01",
                    "content": [{"type": "text", "text": "llm summary"}],
                    "usage": {"prompt_tokens": 2000, "completion_tokens": 1000},
                },
            }
        )

    wrapped = wrap_asgi_app(
        wrapper_app,
        provider_private_key=PROVIDER_PK,
        pricing_mode="fixed",
        metering_mode="cost_plus",
        initial_unit_price_wei=1_000,
        cost_plus_margin=0.20,  # +20% markup
        usd_to_wei_rate=1_000_000.0,  # 6-decimal USDC micro-units
        cost_plus_floor_wei=500,
    )
    ledger = tmp_path / "cost_plus.jsonl"
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=20,
        transport=httpx.ASGITransport(app=wrapped),
        audit_log_path=ledger,
    )

    _, r_hdr = await client.call_tool("http://amortia.local", "header_priced", {}, request_id=1)
    _, r_json = await client.call_tool("http://amortia.local", "json_priced", {}, request_id=2)
    _, r_mod = await client.call_tool("http://amortia.local", "model_priced", {}, request_id=3)

    assert r_hdr.actual_cost == 6_000   # 5,000 * 1.20
    assert r_json.actual_cost == 12_000  # 10,000 * 1.20
    assert r_mod.actual_cost == 1_080   # 900 * 1.20

    rep = verify_audit_ledger(ledger)
    assert rep.valid and rep.total_records == 3 and rep.total_metered_wei == 19_080

    # Verify CLI + AMORTIA_* env vars wire latency_pid + cost_plus cleanly
    monkeypatch.setenv("AMORTIA_TARGET", "http://127.0.0.1:9999")
    monkeypatch.setenv("AMORTIA_PRICING", "latency_pid")
    monkeypatch.setenv("AMORTIA_TARGET_LATENCY_MS", "180")
    monkeypatch.setenv("AMORTIA_METERING", "cost_plus")
    monkeypatch.setenv("AMORTIA_COST_PLUS_MARGIN", "0.25")
    args, app = build_app_from_args([])
    assert args.pricing == "latency_pid" and args.metering == "cost_plus"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        st = (await http.get("/econ/status")).json()
        assert st["pid_info"]["target_latency_ms"] == 180.0
        assert st["cost_plus"]["margin"] == 0.25


@pytest.mark.asyncio
async def test_priority_lanes_pricing_tips_and_real_queue_jumping() -> None:
    lanes = parse_priority_lanes("economy=0, standard=0.25, urgent=1.0")
    assert lanes["urgent"].rank == 0 and lanes["standard"].rank == 1 and lanes["economy"].rank == 2

    # 1. Verify AsyncPriorityGate lets urgent jump ahead of queued economy requests
    gate = AsyncPriorityGate(max_concurrent=1)
    order: list[str] = []
    holder_entered = asyncio.Event()
    release_holder = asyncio.Event()

    async def run_holder() -> None:
        async with gate.acquire(rank=1, tip_wei=250):
            holder_entered.set()
            await release_holder.wait()
            order.append("holder")

    async def run_waiter(name: str, rank: int, tip: int) -> None:
        async with gate.acquire(rank=rank, tip_wei=tip):
            order.append(name)

    t_holder = asyncio.create_task(run_holder())
    await holder_entered.wait()
    t_econ = asyncio.create_task(run_waiter("economy", rank=2, tip=0))
    await asyncio.sleep(0.01)  # economy arrives FIRST
    t_std = asyncio.create_task(run_waiter("standard", rank=1, tip=250))
    await asyncio.sleep(0.01)  # standard arrives SECOND
    t_urg = asyncio.create_task(run_waiter("urgent", rank=0, tip=1000))
    await asyncio.sleep(0.01)  # urgent arrives LAST, must run FIRST after holder!
    release_holder.set()
    await asyncio.gather(t_holder, t_econ, t_std, t_urg)
    assert order == ["holder", "urgent", "standard", "economy"]

    # 2. Full E2E HTTP 402 + X-Amortia-Priority lane pricing with EconomicMCPClient
    upstream = _make_upstream_mcp_app()
    wrapped = wrap_asgi_app(
        upstream,
        provider_private_key=PROVIDER_PK,
        pricing_mode="priority_lanes",
        priority_lanes="economy=0,standard=0.25,urgent=1.0",
        metering_mode="per_call",
        initial_unit_price_wei=1_000,
        epoch_calls_window=10,
        max_concurrent=2,
    )
    assert isinstance(wrapped.state.econ_state.pricing_engine, PriorityLaneController)
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=1,
        transport=httpx.ASGITransport(app=wrapped),
    )
    _, r_econ = await client.call_tool("http://amortia.local", "quote", {}, request_id=1, priority="economy")
    _, r_std = await client.call_tool("http://amortia.local", "quote", {}, request_id=2, priority="standard")
    _, r_urg = await client.call_tool("http://amortia.local", "quote", {}, request_id=3, priority="urgent")

    assert r_econ.actual_cost == 1_000   # base 1000 + 0% tip
    assert r_std.actual_cost == 1_250    # base 1000 + 25% tip
    assert r_urg.actual_cost == 2_000    # base 1000 + 100% tip


@pytest.mark.asyncio
async def test_outcome_conditional_billing_charges_zero_on_errors_deadline_and_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flaky_app = FastAPI()

    @flaky_app.post("/mcp")
    async def handle_flaky(req: Request) -> JSONResponse:
        body = await req.json()
        tool = str((body.get("params") or {}).get("name", ""))
        req_id = body.get("id", 1)

        if tool == "good_audit":
            return JSONResponse(
                content={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"protocol": "aave-v3", "risk_score": 0.12},
                }
            )
        if tool == "http_500":
            return JSONResponse(
                status_code=500,
                content={"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "boom"}},
            )
        if tool == "jsonrpc_err":
            return JSONResponse(
                content={"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "bad args"}}
            )
        if tool == "bad_schema":
            return JSONResponse(
                content={"jsonrpc": "2.0", "id": req_id, "result": {"protocol": "aave-v3"}}  # missing risk_score
            )
        # slow_breach exceeds 25 ms SLA deadline
        await asyncio.sleep(0.05)
        return JSONResponse(
            content={
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"protocol": "aave-v3", "risk_score": 0.12},
            }
        )

    wrapped = wrap_asgi_app(
        flaky_app,
        provider_private_key=PROVIDER_PK,
        pricing_mode="fixed",
        metering_mode="outcome",
        initial_unit_price_wei=5_000,
        outcome_deadline_ms=25.0,
        outcome_failure_floor_wei=0,
        outcome_required_keys=["protocol", "risk_score"],
    )
    ledger = tmp_path / "outcome_audit.jsonl"
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=100_000,
        max_units_per_call=1,
        transport=httpx.ASGITransport(app=wrapped),
        audit_log_path=ledger,
    )

    _, r_ok = await client.call_tool("http://amortia.local", "good_audit", {}, request_id=1)
    _, r_500 = await client.call_tool("http://amortia.local", "http_500", {}, request_id=2)
    _, r_rpc = await client.call_tool("http://amortia.local", "jsonrpc_err", {}, request_id=3)
    _, r_schema = await client.call_tool("http://amortia.local", "bad_schema", {}, request_id=4)
    _, r_slow = await client.call_tool("http://amortia.local", "slow_breach", {}, request_id=5)

    assert r_ok.actual_cost == 5_000
    assert r_500.actual_cost == 0
    assert r_rpc.actual_cost == 0
    assert r_schema.actual_cost == 0
    assert r_slow.actual_cost == 0
    assert client.total_spent_wei == 5_000

    # All 5 calls—including the four 0-cost SLA breaches—have valid signed SHA-256 receipts!
    rep = verify_audit_ledger(ledger)
    assert rep.valid and rep.total_records == 5 and rep.total_metered_wei == 5_000

    # CLI & AMORTIA_* env vars check for priority_lanes + outcome
    monkeypatch.setenv("AMORTIA_TARGET", "http://127.0.0.1:9999")
    monkeypatch.setenv("AMORTIA_PRICING", "priority_lanes")
    monkeypatch.setenv("AMORTIA_PRIORITY_LANES", "economy=0,standard=0.25,urgent=1.5")
    monkeypatch.setenv("AMORTIA_MAX_CONCURRENT", "4")
    monkeypatch.setenv("AMORTIA_METERING", "outcome")
    monkeypatch.setenv("AMORTIA_OUTCOME_DEADLINE_MS", "200")
    monkeypatch.setenv("AMORTIA_OUTCOME_REQUIRED_KEYS", "protocol,risk_score")
    args, app = build_app_from_args([])
    assert args.pricing == "priority_lanes" and args.metering == "outcome"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        st = (await http.get("/econ/status")).json()
        assert st["priority_lanes"]["lanes"]["urgent"]["tip_multiplier"] == 1.5
        assert st["outcome"]["required_keys"] == ["protocol", "risk_score"]


@pytest.mark.asyncio
async def test_per_call_http_503_syncs_channel_counter_without_402_desync(tmp_path: Path) -> None:
    """TN-07 hardening: metered non-200 responses must sync channel spend before raising HTTPStatusError."""
    flaky_app = FastAPI()

    @flaky_app.post("/mcp")
    async def handle_flaky(req: Request) -> JSONResponse:
        body = await req.json()
        tool = str((body.get("params") or {}).get("name", ""))
        req_id = body.get("id", 1)
        if tool == "transient_503":
            return JSONResponse(
                status_code=503,
                content={"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "overloaded"}},
            )
        return JSONResponse(
            content={
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": "recovered"}]},
            }
        )

    wrapped = wrap_asgi_app(
        flaky_app,
        provider_private_key=PROVIDER_PK,
        pricing_mode="fixed",
        metering_mode="per_call",
        initial_unit_price_wei=2_000,
    )
    ledger = tmp_path / "sync_503.jsonl"
    client = EconomicMCPClient(
        CLIENT_A_PK,
        budget_wei=50_000,
        max_units_per_call=1,
        transport=httpx.ASGITransport(app=wrapped),
        audit_log_path=ledger,
    )

    # Call 1 succeeds (2,000 wei)
    _, r1 = await client.call_tool("http://amortia.local", "ok_call", {}, request_id=1)
    assert r1.actual_cost == 2_000

    # Call 2 hits HTTP 503 under per_call: raises HTTPStatusError AND advances local channel counter to 4,000 wei
    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await client.call_tool("http://amortia.local", "transient_503", {}, request_id=2)
    assert exc_info.value.response.status_code == 503
    assert client.total_spent_wei == 4_000

    # Call 3 immediately succeeds with zero HTTP 402 cumulative desync (6,000 wei total)
    _, r3 = await client.call_tool("http://amortia.local", "ok_call", {}, request_id=3)
    assert r3.actual_cost == 2_000
    assert client.total_spent_wei == 6_000

    rep = verify_audit_ledger(ledger)
    assert rep.valid and rep.total_records == 3 and rep.total_metered_wei == 6_000
