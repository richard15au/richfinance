import sys
import types

from app.categorizer import Categorization, categorize, clean_merchant
from app.config import settings


def test_known_subscription_is_recurring():
    assert categorize("NETFLIX.COM") == Categorization("Netflix", "Subscriptions", True)
    assert categorize("SPOTIFY USA").is_recurring is True
    assert categorize("GOOGLE *YOUTUBE").category == "Subscriptions"


def test_known_merchants_get_clean_name_and_category():
    assert categorize("WHOLEFDS MKT #10234") == Categorization("Whole Foods", "Groceries", False)
    assert categorize("UBER *TRIP") == Categorization("Uber", "Transport", False)
    assert categorize("DIRECT DEPOSIT ACME CORP") == Categorization(
        "Acme Corp Payroll", "Income", False
    )


def test_specific_rules_win_over_broader_ones():
    assert categorize("AMAZON PRIME*2K1") == Categorization("Amazon Prime", "Subscriptions", True)
    assert categorize("AMAZON MKTPLACE PMTS") == Categorization("Amazon", "Shopping", False)


def test_clean_merchant_strips_store_numbers_and_markers():
    assert clean_merchant("UBER *TRIP 4471") == "Uber"
    assert clean_merchant("SAFEWAY STORE 1234") == "Safeway Store"
    assert clean_merchant("   ") == "Unknown"


def test_unknown_merchant_falls_back_to_other(monkeypatch):
    monkeypatch.setattr(settings, "llm_fallback_enabled", False)

    assert categorize("ZZZ MYSTERY SHOP") == Categorization("Zzz Mystery Shop", "Other", False)


def _stub_litellm(monkeypatch, completion) -> None:
    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace(completion=completion))
    monkeypatch.setattr(settings, "llm_fallback_enabled", True)


def _answer(content: str):
    def completion(**_):
        message = types.SimpleNamespace(content=content)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

    return completion


def test_llm_fallback_categorizes_unknown_merchant(monkeypatch):
    _stub_litellm(monkeypatch, _answer("Dining\n"))

    assert categorize("THE CORNER BISTRO") == Categorization("The Corner Bistro", "Dining", False)


def test_llm_fallback_failure_falls_back_to_other(monkeypatch):
    def completion(**_):
        raise RuntimeError("ollama is down")

    _stub_litellm(monkeypatch, completion)

    assert categorize("THE CORNER BISTRO") == Categorization("The Corner Bistro", "Other", False)


def test_llm_fallback_ignores_answers_outside_the_category_list(monkeypatch):
    _stub_litellm(monkeypatch, _answer("Yacht Maintenance"))

    assert categorize("THE CORNER BISTRO").category == "Other"


def test_rules_beat_the_llm(monkeypatch):
    def completion(**_):
        raise AssertionError("the LLM must not be called for known merchants")

    _stub_litellm(monkeypatch, completion)

    assert categorize("NETFLIX.COM").category == "Subscriptions"
