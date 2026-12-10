"""Reference unmodified A2A specialist agent exposing /.well-known/agent.json and POST /a2a."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI


def create_a2a_agent(
    name: str = "UZH Specialist Analyst",
    description: str = "Unmodified A2A specialist agent for delegated analysis tasks.",
    url: str = "http://localhost:8001",
    simulated_latency_ms: int = 20,
    tokens_per_task: int = 20,
) -> FastAPI:
    app = FastAPI(title=f"A2A Specialist Agent: {name}")

    @app.get("/.well-known/agent.json")
    async def agent_card() -> dict[str, Any]:
        return {
            "name": name,
            "description": description,
            "url": url,
            "version": "1.0.0",
            "capabilities": {
                "streaming": False,
                "pushNotifications": False,
            },
            "skills": [
                {
                    "id": "analyze_text",
                    "name": "Text Analysis",
                    "description": "Deterministic specialist analysis skill for A2A benchmarks.",
                }
            ],
        }

    @app.post("/a2a")
    async def handle_a2a(payload: dict[str, Any]) -> dict[str, Any]:
        req_id = payload.get("id", 1)
        method = payload.get("method", "")
        params = payload.get("params") or {}

        if method == "tasks/send":
            task_id = str(params.get("id", f"task-{req_id}"))
            message = params.get("message") or {}
            parts = message.get("parts") or []
            user_text = ""
            if parts and isinstance(parts[0], dict):
                user_text = str(parts[0].get("text", ""))

            if simulated_latency_ms > 0:
                await asyncio.sleep(simulated_latency_ms / 1000.0)

            output_tokens = max(tokens_per_task, len(user_text.split()) * 5)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "id": task_id,
                    "status": {"state": "completed"},
                    "artifacts": [
                        {
                            "parts": [
                                {
                                    "type": "text",
                                    "text": f"[{name}] analyzed: {user_text}",
                                }
                            ]
                        }
                    ],
                    "metadata": {
                        "agent_name": name,
                        "output_tokens": output_tokens,
                        "simulated_latency_ms": simulated_latency_ms,
                    },
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported A2A method: {method}"},
        }

    return app


app = create_a2a_agent()
