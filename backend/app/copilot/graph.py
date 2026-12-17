"""LangGraph copilot: route the question, gather verified numbers, write the answer.

The model classifies the question, picks a tool and words the reply; every figure
in the answer comes from :mod:`app.copilot.tools`.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app import tracing
from app.config import settings
from app.copilot import tools

GUARDRAIL = (
    "Educational budgeting insights only — not licensed financial, investment, or tax advice"
)

SYSTEM_PROMPT = (
    "You are the RichFinance budgeting copilot. "
    f'Guardrail: "{GUARDRAIL}". '
    "Quote numbers only from the tool results you are given; never estimate, recompute or "
    "round a figure yourself. If the tool results do not answer the question, say so. "
    "Keep the answer under 120 words."
)

INTENTS = ("spending", "budget", "anomaly", "reports", "general")
INTENT_PROMPT = (
    "Classify this personal-finance question into exactly one intent: "
    + ", ".join(INTENTS)
    + ". Reply with the intent word only."
)
INTENT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("reports", ("report", "archive", "monthly summary")),
    ("anomaly", ("spike", "anomal", "unusual", "duplicate", "suspicious")),
    ("budget", ("budget", "save", "saving", "cut back", "reduce", "afford")),
    (
        "spending",
        (
            "spend",
            "spent",
            "expense",
            "money",
            "compare",
            "versus",
            " vs ",
            "category",
            "merchant",
            "subscription",
            "recurring",
            "cash flow",
            "cashflow",
            "income",
        ),
    ),
)

TOOL_PROMPT = (
    "Pick the tool that answers this personal-finance question. Tools: "
    "get_spending_by_category (debit spend per category for one period), "
    "compare_periods (one category or all spending in two periods), "
    "get_recurring_subscriptions (recurring charges and subscriptions), "
    "get_cashflow_summary (income against spending per month). "
    "Reply with the tool name only."
)

# Where each intent goes after the router.
ROUTES = {
    "spending": "spending_analyst",
    "anomaly": "spending_analyst",
    "reports": "spending_analyst",
    "budget": "budget_coach",
    "general": "final_answer",
}


class LiteLLM:
    """Talks to the configured model (Ollama through LiteLLM)."""

    async def complete(self, messages: list[dict[str, str]]) -> str:
        from litellm import acompletion

        response = await acompletion(
            model=settings.llm_model,
            api_base=settings.ollama_api_base,
            messages=messages,
            temperature=0,
            max_tokens=120,
        )
        return response.choices[0].message.content or ""

    async def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        from litellm import acompletion

        response = await acompletion(
            model=settings.llm_model,
            api_base=settings.ollama_api_base,
            messages=messages,
            temperature=0.2,
            max_tokens=400,
            stream=True,
        )
        async for chunk in response:
            content = chunk.choices[0].delta.content
            if content:
                yield content


DEFAULT_LLM = LiteLLM()

TokenCallback = Callable[[str], Awaitable[None]]


class CopilotState(TypedDict, total=False):
    message: str
    intent: str
    tool_results: list[dict]
    facts: str
    answer: str


def keyword_intent(message: str) -> str:
    """Deterministic intent for when the model does not answer usably."""
    text = f" {message.lower()} "
    for intent, needles in INTENT_KEYWORDS:
        if any(needle in text for needle in needles):
            return intent
    return "general"


async def _classify(message: str, llm) -> str:
    """The router's intent: the model's choice, else keywords."""
    prompt = f"{INTENT_PROMPT}\n\nQuestion: {message}"
    try:
        answer = (await llm.complete([{"role": "user", "content": prompt}])).lower()
    except Exception:
        answer = ""
    return next((intent for intent in INTENTS if intent in answer), keyword_intent(message))


async def _choose_tool(message: str, llm) -> str:
    """The tool to run: the model's choice, else keywords."""
    prompt = f"{TOOL_PROMPT}\n\nQuestion: {message}"
    try:
        answer = (await llm.complete([{"role": "user", "content": prompt}])).lower()
    except Exception:
        answer = ""
    return next(
        (name for name in tools.TOOL_NAMES if name in answer), tools.keyword_tool(message)
    )


def _dollars(value: float) -> str:
    return f"-${abs(value):,.2f}" if value < 0 else f"${value:,.2f}"


def _render_facts(tool_results: list[dict]) -> str:
    """Tool results as the verified-facts block the answer must quote from."""
    blocks = []
    for entry in tool_results:
        name, result = entry["tool"], entry["result"]
        if name == "get_spending_by_category":
            lines = [
                f"Spending {result['start_date']} to {result['end_date']}: "
                f"total {_dollars(result['total'])}"
            ]
            lines += [
                f"- {row['category']}: {_dollars(row['total'])}" for row in result["categories"]
            ]
        elif name == "compare_periods":
            first, second = result["period_a"], result["period_b"]
            change = f"Change: {_dollars(result['change'])}"
            if result["change_pct"] is not None:
                change += f" ({result['change_pct']}%)"
            lines = [
                f"{result['category']} spending {first['start_date']} to "
                f"{first['end_date']}: {_dollars(first['total'])}",
                f"{result['category']} spending {second['start_date']} to "
                f"{second['end_date']}: {_dollars(second['total'])}",
                change,
            ]
        elif name == "get_recurring_subscriptions":
            lines = [
                f"Recurring charges: {result['count']}, monthly total "
                f"{_dollars(result['monthly_total'])}"
            ]
            lines += [
                f"- {row['merchant']} ({row['category']}): {_dollars(row['monthly_amount'])} "
                f"per month, last charged {row['last_charged']}"
                for row in result["subscriptions"]
            ]
        else:  # get_cashflow_summary
            lines = [
                f"Cashflow {result['start_date']} to {result['end_date']}: income "
                f"{_dollars(result['income'])}, spending {_dollars(result['spending'])}, "
                f"net {_dollars(result['net'])}, average monthly net "
                f"{_dollars(result['average_monthly_net'])}"
            ]
            lines += [
                f"- {row['month']}: income {_dollars(row['income'])}, spending "
                f"{_dollars(row['spending'])}, net {_dollars(row['net'])}"
                for row in result["monthly"]
            ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _fallback_answer(state: CopilotState) -> str:
    """Answer used when the model fails: the verified numbers, nothing modelled."""
    facts = state.get("facts") or "No tool results."
    return (
        "The local model is unavailable, so here are the verified numbers only:\n"
        f"{facts}\n\n{GUARDRAIL}."
    )


def build_graph(session: AsyncSession, llm=None, on_token: TokenCallback | None = None):
    """Compile the copilot graph. ``llm`` needs ``complete`` and ``stream`` methods."""
    llm = llm or DEFAULT_LLM

    async def router(state: CopilotState) -> CopilotState:
        async with tracing.span("copilot.router"):
            intent = await _classify(state["message"], llm)
        return {"intent": intent}

    async def spending_analyst(state: CopilotState) -> CopilotState:
        tool_name = await _choose_tool(state["message"], llm)
        async with tracing.span("copilot.spending_analyst", tool=tool_name):
            results = [await tools.call_tool(tool_name, session, state["message"])]
            facts = _render_facts(results)
        return {"tool_results": results, "facts": facts}

    async def budget_coach(state: CopilotState) -> CopilotState:
        async with tracing.span("copilot.budget_coach"):
            results = [
                await tools.call_tool("get_spending_by_category", session, state["message"]),
                await tools.call_tool("get_cashflow_summary", session, state["message"]),
            ]
            facts = _render_facts(results)
        return {"tool_results": results, "facts": facts}

    async def final_answer(state: CopilotState) -> CopilotState:
        facts = state.get("facts") or "No tool results: the data cannot answer this question."
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Question: {state['message']}\n\nVerified tool results:\n{facts}",
            },
        ]
        chunks: list[str] = []
        async with tracing.span("copilot.final_answer", intent=state.get("intent", "general")):
            try:
                async for token in llm.stream(messages):
                    chunks.append(token)
                    if on_token is not None:
                        await on_token(token)
            except Exception:
                # A dead model must not cost the user the verified numbers.
                separator = "\n\n" if chunks else ""
                fallback = f"{separator}{_fallback_answer(state)}"
                chunks.append(fallback)
                if on_token is not None:
                    await on_token(fallback)
        return {"answer": "".join(chunks)}

    graph = StateGraph(CopilotState)
    graph.add_node("router", router)
    graph.add_node("spending_analyst", spending_analyst)
    graph.add_node("budget_coach", budget_coach)
    graph.add_node("final_answer", final_answer)
    graph.add_edge(START, "router")
    graph.add_conditional_edges(
        "router",
        lambda state: ROUTES[state["intent"]],
        sorted(set(ROUTES.values())),
    )
    graph.add_edge("spending_analyst", "final_answer")
    graph.add_edge("budget_coach", "final_answer")
    graph.add_edge("final_answer", END)
    return graph.compile()


async def run_copilot(
    session: AsyncSession,
    message: str,
    *,
    llm=None,
    on_token: TokenCallback | None = None,
) -> CopilotState:
    """Answer one user message; returns the final state (intent, tool results, answer)."""
    initial: CopilotState = {
        "message": message,
        "intent": "general",
        "tool_results": [],
        "facts": "",
        "answer": "",
    }
    return await build_graph(session, llm=llm, on_token=on_token).ainvoke(initial)
