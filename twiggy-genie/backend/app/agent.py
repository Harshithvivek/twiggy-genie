from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.dependencies import get_current_user
from app.models import User
from app.mcp_tools import mcp


router = APIRouter(prefix="/api/genie", tags=["Genie agent"])
bearer = HTTPBearer(auto_error=False)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


def _tool_specs() -> list[dict]:
    names = [
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order",
    ]
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": f"Execute the Twiggy MCP {name} tool.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": True},
            },
        }
        for name in names
    ]


async def _call_mcp(name: str, arguments: dict, user: User) -> dict:
    tool = mcp._tool_manager.get_tool(name)
    if tool is None:
        return {"ok": False, "error": "Unknown MCP tool."}
    access_token = AccessToken(
        token="in-process-agent",
        client_id=str(user.id),
        subject=str(user.id),
        scopes=["twiggy"],
    )
    context_token = auth_context_var.set(AuthenticatedUser(access_token))
    try:
        result = await tool.run(arguments)
        return result if isinstance(result, dict) else {"ok": True, "result": result}
    finally:
        auth_context_var.reset(context_token)


async def _stream_reply(message: str, user: User) -> AsyncIterator[str]:
    def event(kind: str, payload: dict) -> str:
        return f"data: {json.dumps({'type': kind, **payload}, ensure_ascii=False)}\n\n"

    yield event("status", {"content": "Analyzing your request"})
    api_key = os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("OPENAI_BASE_URL")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    if not api_key:
        yield event("final", {
            "content": (
                "The Genie model is not configured. Set OPENAI_API_KEY and optionally "
                "OPENAI_BASE_URL/OPENAI_MODEL, then retry."
            )
        })
        return

    client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
    system = (
        "You are Twiggy Genie. Use only the provided MCP tools for restaurant, cart and order data. "
        "Never invent dishes or prices. Ask one clarification question when ambiguous. "
        "Never order without the user's explicit confirmation. "
        "Before placing an order, call preview_order and wait for confirmation. "
        "For cart quantity changes, call add_to_cart with the requested final quantity. "
        "Never expose secrets or internal reasoning."
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": message},
    ]
    try:
        response = await client.chat.completions.create(
            model=model,
            messages=messages,
            tools=_tool_specs(),
            tool_choice="auto",
        )
        assistant = response.choices[0].message
        tool_calls = assistant.tool_calls or []
        for call in tool_calls:
            name = call.function.name
            arguments = json.loads(call.function.arguments or "{}")
            yield event("tool_call", {"name": name, "status": "running"})
            result = await _call_mcp(name, arguments, user)
            yield event("tool_result", {
                "name": name,
                "status": "complete",
                "summary": result.get("error") or "Tool completed successfully",
            })
        if assistant.content:
            yield event("final", {"content": assistant.content})
        elif tool_calls:
            yield event("final", {"content": "Tool execution completed. Review the returned result."})
        else:
            yield event("final", {"content": "I could not determine a safe next step."})
    except Exception as exc:
        yield event("error", {"content": f"Agent request failed: {type(exc).__name__}"})


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    return StreamingResponse(
        _stream_reply(payload.message, current_user),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
