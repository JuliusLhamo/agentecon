"""Example 01: Unmodified Local GPU / vLLM RAG MCP Server.

Zero payment, pricing, or blockchain logic lives here — `amortia-proxy` wraps this
service non-invasively on :8080 and adds EIP-1559 dynamic pricing + x402 vouchers.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
from fastapi import FastAPI

CORPUS: list[dict[str, str]] = [
    {
        "id": "doc-eip1559",
        "title": "EIP-1559 Agent Congestion Pricing",
        "text": (
            "EIP-1559 multiplicative base fees keep utilization near target u* and remain "
            "locally stable whenever step size delta times demand elasticity eta is below 2."
        ),
    },
    {
        "id": "doc-batching",
        "title": "OP-Stack L2 Multi-Channel Batch Settlement",
        "text": (
            "Aggregating C=15 cumulative EIP-712 channels of K=500 calls compresses Base Sepolia "
            "execution gas by 1,130x to 78.8 gas/call with O(1) Pull-Over-Push claims."
        ),
    },
    {
        "id": "doc-stablecoin",
        "title": "Two-Sided Stablecoin Settlement Safety",
        "text": (
            "Volatile tokens trigger client bank runs on surges and provider haircuts on crashes; "
            "USD-pegged stablecoins bound worst-batch tail haircuts even during SVB depegs."
        ),
    },
]


def _retrieve_context(query: str) -> list[dict[str, str]]:
    terms = {w.lower().strip(".,?!") for w in query.split() if len(w) > 2}
    scored = []
    for doc in CORPUS:
        haystack = f"{doc['title']} {doc['text']}".lower()
        score = sum(1 for t in terms if t in haystack)
        scored.append((score, doc))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [doc for _, doc in scored[:2]]


def create_app() -> FastAPI:
    app = FastAPI(title="Unmodified Local GPU / vLLM RAG MCP Server")
    llm_base_url = os.environ.get("LLM_BASE_URL")
    llm_model = os.environ.get("LLM_MODEL", "mlx-community/Qwen2.5-3B-Instruct-4bit")
    sim_latency_ms = int(os.environ.get("SIM_GPU_LATENCY_MS", "25"))

    @app.post("/mcp")
    async def handle_mcp(payload: dict[str, Any]) -> dict[str, Any]:
        req_id = payload.get("id", 1)
        method = payload.get("method", "")
        params = payload.get("params") or {}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": "rag_query",
                            "description": "Retrieve top-k technical passages and synthesize an answer.",
                        }
                    ]
                },
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            if tool_name != "rag_query":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }

            query = str(args.get("query", "")).strip()
            docs = _retrieve_context(query)
            context_block = " ".join(f"[{d['id']}] {d['text']}" for d in docs)

            if llm_base_url:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    r = await client.post(
                        f"{llm_base_url.rstrip('/')}/chat/completions",
                        json={
                            "model": llm_model,
                            "messages": [
                                {"role": "system", "content": "Answer concisely using only the provided context."},
                                {"role": "user", "content": f"Context: {context_block}\n\nQuestion: {query}"},
                            ],
                            "max_tokens": 96,
                        },
                    )
                    r.raise_for_status()
                    data = r.json()
                    answer = data["choices"][0]["message"]["content"]
                    out_tokens = int(data.get("usage", {}).get("completion_tokens", 32))
            else:
                if sim_latency_ms > 0:
                    await asyncio.sleep(sim_latency_ms / 1000.0)
                answer = f"Answer for '{query}': {context_block}"
                out_tokens = max(20, len(answer.split()) * 2)

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": answer}],
                    "sources": [d["id"] for d in docs],
                    "usage": {"output_tokens": out_tokens},
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported method: {method}"},
        }

    return app


app = create_app()
