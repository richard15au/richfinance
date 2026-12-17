"""Best-effort Arize Phoenix tracing for the copilot.

Traces are a bonus: when the packages are missing or the collector is
unreachable, ``setup_tracing`` leaves tracing off and ``span`` becomes a no-op,
so the app keeps answering questions.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.config import settings

_TRACING_READY = False


def setup_tracing() -> bool:
    """Send spans to the local Phoenix collector. Idempotent; ``False`` when off."""
    global _TRACING_READY
    if _TRACING_READY:
        return True
    try:
        from phoenix.otel import register

        register(project_name="richfinance", endpoint=settings.phoenix_collector_endpoint)
    except Exception:
        return False
    _TRACING_READY = True
    return True


def _tracer():
    if not _TRACING_READY:
        return None
    try:
        from opentelemetry import trace
    except Exception:
        return None
    return trace.get_tracer("richfinance.copilot")


def _attribute(value: object) -> str | bool | int | float:
    return value if isinstance(value, (bool, int, float, str)) else str(value)


@asynccontextmanager
async def span(name: str, **attributes: object) -> AsyncIterator[None]:
    """Open a span named ``name`` with ``richfinance.*`` attributes."""
    tracer = _tracer()
    if tracer is None:
        yield
        return
    with tracer.start_as_current_span(name) as current:
        for key, value in attributes.items():
            current.set_attribute(f"richfinance.{key}", _attribute(value))
        yield
