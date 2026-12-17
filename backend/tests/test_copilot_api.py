"""POST /api/copilot/chat streams tokens and the tool results, and stores the exchange."""

import json
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, select

from app import tracing
from app.db import SessionLocal
from app.main import app
from app.models import ChatMessage, ChatSession
from app.routers.copilot import llm_client
from app.seed import DEMO_USER_ID


class EchoLLM:
    """Model stand-in: no classification, a fixed streamed answer."""

    async def complete(self, messages: list[dict[str, str]]) -> str:
        return ""

    async def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield "Here you go."


async def _clear_chat() -> None:
    async with SessionLocal() as session:
        await session.execute(delete(ChatSession).where(ChatSession.user_id == DEMO_USER_ID))
        await session.commit()


@pytest.fixture(autouse=True)
def no_tracing(monkeypatch):
    """Spans must stay silent here: no Phoenix collector runs during tests."""
    monkeypatch.setattr(tracing, "_TRACING_READY", False)
    monkeypatch.setattr(tracing, "setup_tracing", lambda: False)


@pytest.fixture(autouse=True)
async def empty_chat_history() -> AsyncIterator[None]:
    await _clear_chat()
    yield
    await _clear_chat()


@pytest.fixture
def stub_llm():
    app.dependency_overrides[llm_client] = lambda: EchoLLM()
    yield
    app.dependency_overrides.pop(llm_client, None)


async def _chat(client, message: str, session_id: int | None = None):
    payload: dict[str, object] = {"message": message}
    if session_id is not None:
        payload["session_id"] = session_id
    response = await client.post("/api/copilot/chat", json=payload)
    assert response.status_code == 200, response.text
    lines = [line for line in response.text.splitlines() if line.strip()]
    return response, [json.loads(line) for line in lines]


async def test_chat_streams_tokens_then_the_tool_results(client, stub_llm):
    response, events = await _chat(client, "List my recurring subscriptions")

    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert [event["type"] for event in events] == ["token", "done"]
    assert events[0]["content"] == "Here you go."
    done = events[-1]
    assert done["intent"] == "spending"
    assert done["session_id"] > 0
    (result,) = done["tool_results"]
    assert result["tool"] == "get_recurring_subscriptions"
    assert result["result"]["monthly_total"] > 0


async def test_chat_persists_the_conversation(client, stub_llm):
    _, events = await _chat(client, "List my recurring subscriptions")
    session_id = events[-1]["session_id"]

    async with SessionLocal() as session:
        conversation = await session.get(ChatSession, session_id)
        stored = list(
            (
                await session.scalars(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id)
                )
            ).all()
        )

    assert conversation.user_id == DEMO_USER_ID
    assert conversation.title == "List my recurring subscriptions"
    assert [message.role for message in stored] == ["user", "assistant"]
    assert stored[0].content == "List my recurring subscriptions"
    assert stored[1].content == "Here you go."


async def test_follow_up_message_continues_the_same_session(client, stub_llm):
    _, first = await _chat(client, "List my recurring subscriptions")
    session_id = first[-1]["session_id"]

    _, second = await _chat(client, "Compare my dining spend this month vs last month", session_id)

    assert second[-1]["session_id"] == session_id
    assert second[-1]["tool_results"][0]["tool"] == "compare_periods"
    async with SessionLocal() as session:
        roles = list(
            (
                await session.scalars(
                    select(ChatMessage.role)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id)
                )
            ).all()
        )
    assert roles == ["user", "assistant", "user", "assistant"]


async def test_unknown_session_is_404(client, stub_llm):
    response = await client.post(
        "/api/copilot/chat", json={"message": "hi", "session_id": 999999}
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "chat session not found"}


async def test_unknown_session_stores_nothing(client, stub_llm):
    await client.post("/api/copilot/chat", json={"message": "hi", "session_id": 999999})

    async with SessionLocal() as session:
        sessions = list(
            (
                await session.scalars(
                    select(ChatSession).where(ChatSession.user_id == DEMO_USER_ID)
                )
            ).all()
        )
    assert sessions == []


@pytest.mark.parametrize("message", ["", "   ", "x" * 2001])
async def test_blank_or_oversized_messages_are_rejected(client, stub_llm, message):
    response = await client.post("/api/copilot/chat", json={"message": message})

    assert response.status_code == 422
