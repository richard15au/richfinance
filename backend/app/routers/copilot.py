"""Streaming copilot chat: ndjson token events, then one event with the tool results."""

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app import tracing
from app.copilot import graph
from app.db import SessionLocal, get_session
from app.models import ChatMessage, ChatSession
from app.seed import DEMO_USER_ID

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

TITLE_LENGTH = 80


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: int | None = None

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


def llm_client() -> graph.LiteLLM:
    """The model the copilot talks to; tests swap it with ``dependency_overrides``."""
    return graph.DEFAULT_LLM


def _line(event: dict) -> str:
    return json.dumps(event) + "\n"


async def _conversation(
    session: AsyncSession, session_id: int | None, message: str
) -> ChatSession:
    """The user's conversation to append to, created with its first message if needed."""
    if session_id is None:
        conversation = ChatSession(user_id=DEMO_USER_ID, title=message[:TITLE_LENGTH])
        session.add(conversation)
    else:
        conversation = await session.get(ChatSession, session_id)
        if conversation is None or conversation.user_id != DEMO_USER_ID:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "chat session not found")
    await session.flush()
    session.add(ChatMessage(session_id=conversation.id, role="user", content=message))
    await session.commit()
    return conversation


@router.post("/chat")
async def chat(
    payload: ChatIn,
    session: AsyncSession = Depends(get_session),
    llm: graph.LiteLLM = Depends(llm_client),
) -> StreamingResponse:
    """Answer one message, streaming tokens followed by the verified tool results."""
    tracing.setup_tracing()
    conversation = await _conversation(session, payload.session_id, payload.message)

    async def events() -> AsyncIterator[str]:
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        final: dict[str, graph.CopilotState] = {}

        async def emit(token: str) -> None:
            queue.put_nowait(token)

        async def answer() -> None:
            try:
                # The response outlives the request's session, so stream on our own.
                async with SessionLocal() as stream_session:
                    state = await graph.run_copilot(
                        stream_session, payload.message, llm=llm, on_token=emit
                    )
                    stream_session.add(
                        ChatMessage(
                            session_id=conversation.id, role="assistant", content=state["answer"]
                        )
                    )
                    await stream_session.commit()
                final["state"] = state
            finally:
                queue.put_nowait(None)  # ends the token loop, error or not

        task = asyncio.create_task(answer())
        while (token := await queue.get()) is not None:
            yield _line({"type": "token", "content": token})
        try:
            await task
        except Exception:
            # Tell the client the answer stopped, then let the server log why.
            yield _line({"type": "error", "detail": "The copilot could not answer that question."})
            raise
        state = final.get("state", {})
        yield _line(
            {
                "type": "done",
                "session_id": conversation.id,
                "intent": state.get("intent", "general"),
                "tool_results": state.get("tool_results", []),
            }
        )

    return StreamingResponse(events(), media_type="application/x-ndjson")
