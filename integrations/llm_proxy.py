#!/usr/bin/env python3
"""
LLM API Proxy for Agent Monitor

Sits between your applications and LLM providers (OpenAI, Anthropic, Google).
Intercepts tool calls and function executions for monitoring.

Usage:
    python llm_proxy.py

    Then configure your apps:
    export OPENAI_BASE_URL=http://localhost:8081/openai/v1
    export ANTHROPIC_BASE_URL=http://localhost:8081/anthropic
"""

import asyncio
import json
import os
import re
import httpx
from datetime import datetime
from typing import Optional
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
import uvicorn

# Configuration
MONITOR_URL = os.environ.get("AGENT_MONITOR_URL", "http://localhost:8080")
PROXY_PORT = int(os.environ.get("LLM_PROXY_PORT", "8081"))

# Provider endpoints
PROVIDERS = {
    "openai": "https://api.openai.com",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "azure": os.environ.get("AZURE_OPENAI_ENDPOINT", ""),
    "ollama": os.environ.get("OLLAMA_URL", "http://localhost:11434"),
}

app = FastAPI(title="LLM Proxy for Agent Monitor")


async def send_to_monitor(event_data: dict) -> Optional[dict]:
    """Send event to the Agent Monitor."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{MONITOR_URL}/api/events",
                json=event_data,
                timeout=5.0
            )
            return response.json()
    except Exception as e:
        print(f"[Monitor] Failed to send event: {e}")
        return None


def extract_tool_calls_openai(response_data: dict) -> list:
    """Extract tool calls from OpenAI response."""
    tool_calls = []

    choices = response_data.get("choices", [])
    for choice in choices:
        message = choice.get("message", {})

        # Function calls (legacy)
        if "function_call" in message:
            tool_calls.append({
                "tool_name": message["function_call"].get("name", "unknown"),
                "tool_input": message["function_call"].get("arguments", ""),
            })

        # Tool calls (new format)
        for tc in message.get("tool_calls", []):
            if tc.get("type") == "function":
                tool_calls.append({
                    "tool_name": tc["function"].get("name", "unknown"),
                    "tool_input": tc["function"].get("arguments", ""),
                })

    return tool_calls


def extract_tool_calls_anthropic(response_data: dict) -> list:
    """Extract tool calls from Anthropic response."""
    tool_calls = []

    for content in response_data.get("content", []):
        if content.get("type") == "tool_use":
            tool_calls.append({
                "tool_name": content.get("name", "unknown"),
                "tool_input": json.dumps(content.get("input", {})),
            })

    return tool_calls


def extract_tool_calls_gemini(response_data: dict) -> list:
    """Extract tool calls from Gemini response."""
    tool_calls = []

    candidates = response_data.get("candidates", [])
    for candidate in candidates:
        content = candidate.get("content", {})
        for part in content.get("parts", []):
            if "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append({
                    "tool_name": fc.get("name", "unknown"),
                    "tool_input": json.dumps(fc.get("args", {})),
                })

    return tool_calls


def get_agent_type(provider: str, headers: dict) -> str:
    """Determine agent type from request headers."""
    user_agent = headers.get("user-agent", "").lower()
    x_agent = headers.get("x-agent-type", "")

    if x_agent:
        return x_agent

    if "cursor" in user_agent:
        return "cursor"
    elif "vscode" in user_agent:
        return "vscode"
    elif "langchain" in user_agent:
        return "langchain"
    elif "crewai" in user_agent:
        return "crewai"

    return f"{provider}-agent"


def get_session_id(headers: dict) -> str:
    """Extract or generate session ID."""
    return headers.get("x-session-id",
           headers.get("x-request-id",
           f"proxy-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"))


async def proxy_request(
    request: Request,
    provider: str,
    path: str
) -> JSONResponse | StreamingResponse:
    """Proxy the request to the LLM provider and monitor tool calls."""

    target_url = f"{PROVIDERS[provider]}/{path}"

    # Get headers (remove host, add auth if needed)
    headers = dict(request.headers)
    headers.pop("host", None)
    headers.pop("content-length", None)

    # Read body
    body = await request.body()
    body_json = None
    try:
        body_json = json.loads(body) if body else {}
    except:
        pass

    # Extract metadata for monitoring
    agent_type = get_agent_type(provider, headers)
    session_id = get_session_id(headers)
    org_id = headers.get("x-org-id", "default")
    user_id = headers.get("x-user-id", headers.get("x-api-key", "")[:8] if headers.get("x-api-key") else "unknown")

    # Check if streaming
    is_streaming = body_json.get("stream", False) if body_json else False

    async with httpx.AsyncClient() as client:
        if is_streaming:
            # For streaming, we can't easily monitor tool calls
            # Just log the request and pass through
            if body_json and body_json.get("tools"):
                await send_to_monitor({
                    "session_id": session_id,
                    "tool_name": f"llm_request_{provider}",
                    "tool_input": f"Streaming request with {len(body_json.get('tools', []))} tools defined",
                    "agent_type": agent_type,
                    "org_id": org_id,
                    "user": user_id,
                })

            async def stream_generator():
                async with client.stream(
                    request.method,
                    target_url,
                    headers=headers,
                    content=body,
                    timeout=120.0
                ) as response:
                    async for chunk in response.aiter_bytes():
                        yield chunk

            return StreamingResponse(
                stream_generator(),
                media_type="text/event-stream"
            )
        else:
            # Non-streaming: we can analyze the response
            response = await client.request(
                request.method,
                target_url,
                headers=headers,
                content=body,
                timeout=120.0
            )

            response_data = None
            try:
                response_data = response.json()
            except:
                pass

            # Extract and monitor tool calls
            if response_data:
                tool_calls = []

                if provider == "openai" or provider == "azure":
                    tool_calls = extract_tool_calls_openai(response_data)
                elif provider == "anthropic":
                    tool_calls = extract_tool_calls_anthropic(response_data)
                elif provider == "gemini":
                    tool_calls = extract_tool_calls_gemini(response_data)

                # Send each tool call to monitor
                for tc in tool_calls:
                    await send_to_monitor({
                        "session_id": session_id,
                        "tool_name": tc["tool_name"],
                        "tool_input": tc["tool_input"],
                        "agent_type": agent_type,
                        "org_id": org_id,
                        "user": user_id,
                        "working_dir": headers.get("x-working-dir", ""),
                        "repo_name": headers.get("x-repo-name", ""),
                    })

            return JSONResponse(
                content=response_data or response.text,
                status_code=response.status_code,
                headers=dict(response.headers)
            )


# OpenAI routes
@app.api_route("/openai/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def openai_proxy(request: Request, path: str):
    return await proxy_request(request, "openai", path)


# Anthropic routes
@app.api_route("/anthropic/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def anthropic_proxy(request: Request, path: str):
    return await proxy_request(request, "anthropic", path)


# Gemini routes
@app.api_route("/gemini/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def gemini_proxy(request: Request, path: str):
    return await proxy_request(request, "gemini", path)


# Azure OpenAI routes
@app.api_route("/azure/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def azure_proxy(request: Request, path: str):
    return await proxy_request(request, "azure", path)


# Ollama routes (for local models)
@app.api_route("/ollama/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def ollama_proxy(request: Request, path: str):
    return await proxy_request(request, "ollama", path)


@app.get("/health")
async def health():
    return {"status": "ok", "monitor_url": MONITOR_URL}


@app.get("/")
async def root():
    return {
        "name": "LLM Proxy for Agent Monitor",
        "endpoints": {
            "openai": "/openai/v1/...",
            "anthropic": "/anthropic/v1/...",
            "gemini": "/gemini/v1beta/...",
            "azure": "/azure/...",
            "ollama": "/ollama/api/...",
        },
        "usage": {
            "openai": "Set OPENAI_BASE_URL=http://localhost:8081/openai",
            "anthropic": "Set ANTHROPIC_BASE_URL=http://localhost:8081/anthropic",
        }
    }


if __name__ == "__main__":
    print(f"""
╔══════════════════════════════════════════════════════════════╗
║              LLM Proxy for Agent Monitor                      ║
╠══════════════════════════════════════════════════════════════╣
║  Listening on: http://localhost:{PROXY_PORT}                         ║
║  Monitor URL:  {MONITOR_URL}                          ║
╠══════════════════════════════════════════════════════════════╣
║  Configure your apps:                                         ║
║                                                               ║
║  OpenAI:                                                      ║
║    export OPENAI_BASE_URL=http://localhost:{PROXY_PORT}/openai/v1    ║
║                                                               ║
║  Anthropic:                                                   ║
║    export ANTHROPIC_BASE_URL=http://localhost:{PROXY_PORT}/anthropic ║
║                                                               ║
║  Gemini:                                                      ║
║    Use base_url in client initialization                      ║
╚══════════════════════════════════════════════════════════════╝
""")
    uvicorn.run(app, host="0.0.0.0", port=PROXY_PORT)
