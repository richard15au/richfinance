"""The copilot graph: routing, verified numbers, guardrail and the injected model."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import tracing
from app.copilot import graph, tools
from app.db import SessionLocal


class StubLLM:
    """Scripted model: ``replies`` answer ``complete`` in order, ``chunks`` stream."""

    def __init__(
        self,
        replies: tuple[object, ...] = (),
        chunks: tuple[str, ...] = ("The answer.",),
        stream_error: bool = False,
    ) -> None:
        self.replies = list(replies)
        self.chunks = chunks
        self.stream_error = stream_error
        self.prompts: list[list[dict[str, str]]] = []

    async def complete(self, messages: list[dict[str, str]]) -> str:
        self.prompts.append(messages)
        reply = self.replies.pop(0) if self.replies else ""
        if isinstance(reply, Exception):
            raise reply
        return str(reply)

    async def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        self.prompts.append(messages)
        if self.stream_error:
            raise RuntimeError("ollama is down")
        for chunk in self.chunks:
            yield chunk


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as db:
        yield db


@pytest.fixture(autouse=True)
def no_tracing(monkeypatch):
    """Spans must stay silent here: no Phoenix collector runs during tests."""
    monkeypatch.setattr(tracing, "_TRACING_READY", False)
    monkeypatch.setattr(tracing, "setup_tracing", lambda: False)


async def test_router_uses_the_intent_the_model_chose(session):
    state = await graph.run_copilot(session, "Where can I save money?", llm=StubLLM(["budget"]))

    assert state["intent"] == "budget"


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("Where did my money go this month?", "spending"),
        ("List my recurring subscriptions", "spending"),
        ("Any spending spikes this month?", "anomaly"),
        ("Where can I save money each month?", "budget"),
        ("Show me the monthly report", "reports"),
        ("Hello there", "general"),
    ],
)
async def test_router_falls_back_to_keywords_when_the_model_fails(session, message, intent):
    state = await graph.run_copilot(session, message, llm=StubLLM([RuntimeError("down")]))

    assert state["intent"] == intent


async def test_router_falls_back_when_the_model_answer_is_unusable(session):
    llm = StubLLM(["I am not sure"])

    state = await graph.run_copilot(session, "List my recurring subscriptions", llm=llm)

    assert state["intent"] == "spending"


async def test_spending_analyst_runs_the_chosen_tool(session):
    message = "Compare my dining spend this month vs last month"
    llm = StubLLM(["spending", "compare_periods"], chunks=("Dining is up.",))

    state = await graph.run_copilot(session, message, llm=llm)

    (result,) = state["tool_results"]
    assert result["tool"] == "compare_periods"
    assert result["result"]["category"] == "Dining"
    assert result["result"] == await tools.compare_periods(
        session, **tools.tool_arguments("compare_periods", message)
    )
    assert state["answer"] == "Dining is up."


async def test_tool_choice_falls_back_to_keywords_when_the_model_fails(session):
    llm = StubLLM(["spending", RuntimeError("down")])

    state = await graph.run_copilot(session, "List my recurring subscriptions", llm=llm)

    (result,) = state["tool_results"]
    assert result["tool"] == "get_recurring_subscriptions"
    merchants = {row["merchant"] for row in result["result"]["subscriptions"]}
    assert {"Netflix", "Spotify"} <= merchants


async def test_general_questions_skip_the_tools(session):
    llm = StubLLM(["general"], chunks=("I can summarise your spending.",))

    state = await graph.run_copilot(session, "What can you do?", llm=llm)

    assert state["tool_results"] == []
    assert state["answer"] == "I can summarise your spending."


async def test_budget_coach_gathers_spending_and_cashflow(session):
    state = await graph.run_copilot(
        session, "Where can I save money each month?", llm=StubLLM(["budget"])
    )

    assert [row["tool"] for row in state["tool_results"]] == [
        "get_spending_by_category",
        "get_cashflow_summary",
    ]
    assert len(state["tool_results"][1]["result"]["monthly"]) == 6


async def test_the_answer_prompt_carries_the_guardrail_and_the_tool_results(session):
    llm = StubLLM(["spending", "get_recurring_subscriptions"], chunks=("ok",))

    await graph.run_copilot(session, "List my recurring subscriptions", llm=llm)

    system, user = llm.prompts[-1]
    assert system["role"] == "system"
    assert graph.GUARDRAIL in system["content"]
    assert "Quote numbers only from the tool results" in system["content"]
    assert "Verified tool results:" in user["content"]
    assert "$15.49" in user["content"]  # Netflix, straight from the tool


async def test_model_failure_still_returns_the_verified_numbers(session):
    llm = StubLLM(["spending", "get_recurring_subscriptions"], stream_error=True)
    tokens: list[str] = []

    async def on_token(token: str) -> None:
        tokens.append(token)

    state = await graph.run_copilot(
        session, "List my recurring subscriptions", llm=llm, on_token=on_token
    )

    assert graph.GUARDRAIL in state["answer"]
    assert "$15.49" in state["answer"]
    assert "".join(tokens) == state["answer"]


async def test_tokens_are_streamed_in_order(session):
    llm = StubLLM(["general"], chunks=("Hello", " ", "there"))
    tokens: list[str] = []

    async def on_token(token: str) -> None:
        tokens.append(token)

    state = await graph.run_copilot(session, "Hi", llm=llm, on_token=on_token)

    assert tokens == ["Hello", " ", "there"]
    assert state["answer"] == "Hello there"
