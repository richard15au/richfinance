"""Categorize imported transactions.

A deterministic rule table handles known merchants. Only when no rule matches and
``LLM_FALLBACK_ENABLED`` is set do we ask the local LLM; any failure falls back to
the ``Other`` category.
"""

import re
from dataclasses import dataclass

from app.config import settings

DEFAULT_CATEGORY = "Other"
CATEGORIES = (
    "Groceries",
    "Dining",
    "Transport",
    "Shopping",
    "Utilities",
    "Housing",
    "Health",
    "Subscriptions",
    "Transfer",
    "Income",
    DEFAULT_CATEGORY,
)

# (needle in the upper-cased description, merchant, category, is_recurring).
# First match wins, so narrower needles come before broader ones.
RULES: tuple[tuple[str, str, str, bool], ...] = (
    # Subscriptions: the recurring charges.
    ("NETFLIX", "Netflix", "Subscriptions", True),
    ("SPOTIFY", "Spotify", "Subscriptions", True),
    ("YOUTUBE", "YouTube Premium", "Subscriptions", True),
    ("ICLOUD", "iCloud+", "Subscriptions", True),
    ("APPLE.COM", "Apple", "Subscriptions", True),
    ("DISNEY", "Disney+", "Subscriptions", True),
    ("HULU", "Hulu", "Subscriptions", True),
    ("ADOBE", "Adobe", "Subscriptions", True),
    ("GITHUB", "GitHub", "Subscriptions", True),
    ("OPENAI", "ChatGPT", "Subscriptions", True),
    ("AMAZON PRIME", "Amazon Prime", "Subscriptions", True),
    ("AMZN PRIME", "Amazon Prime", "Subscriptions", True),
    # Income and internal transfers.
    ("DIRECT DEPOSIT", "Acme Corp Payroll", "Income", False),
    ("PAYROLL", "Payroll", "Income", False),
    ("INTEREST", "Interest", "Income", False),
    ("PAYMENT RECEIVED", "Card Payment", "Transfer", False),
    ("TRANSFER", "Transfer", "Transfer", False),
    # Bills.
    ("SKYLINE", "Skyline Apartments", "Housing", False),
    ("RENT PAYMENT", "Rent", "Housing", False),
    ("XFINITY", "Comcast", "Utilities", True),
    ("COMCAST", "Comcast", "Utilities", True),
    ("CITY POWER", "City Power & Water", "Utilities", False),
    ("VERIZON", "Verizon", "Utilities", True),
    # Groceries.
    ("WHOLEFDS", "Whole Foods", "Groceries", False),
    ("WHOLE FOODS", "Whole Foods", "Groceries", False),
    ("TRADER JOE", "Trader Joe's", "Groceries", False),
    ("SAFEWAY", "Safeway", "Groceries", False),
    ("KROGER", "Kroger", "Groceries", False),
    ("COSTCO", "Costco", "Groceries", False),
    # Dining.
    ("SWEETGREEN", "Sweetgreen", "Dining", False),
    ("BLUE BOTTLE", "Blue Bottle Coffee", "Dining", False),
    ("TARTINE", "Tartine Bakery", "Dining", False),
    ("SUSHI", "Sushi", "Dining", False),
    ("CHIPOTLE", "Chipotle", "Dining", False),
    ("STARBUCKS", "Starbucks", "Dining", False),
    ("MCDONALD", "McDonald's", "Dining", False),
    ("DOORDASH", "DoorDash", "Dining", False),
    # Transport.
    ("UBER", "Uber", "Transport", False),
    ("LYFT", "Lyft", "Transport", False),
    ("SHELL", "Shell", "Transport", False),
    ("CHEVRON", "Chevron", "Transport", False),
    # Shopping.
    ("AMAZON", "Amazon", "Shopping", False),
    ("TARGET", "Target", "Shopping", False),
    ("WALMART", "Walmart", "Shopping", False),
    ("BEST BUY", "Best Buy", "Shopping", False),
    # Health.
    ("EQUINOX", "Equinox", "Health", False),
    ("CVS", "CVS", "Health", False),
    ("WALGREENS", "Walgreens", "Health", False),
)


@dataclass(frozen=True)
class Categorization:
    merchant: str
    category: str
    is_recurring: bool


def clean_merchant(raw_description: str) -> str:
    """Readable merchant name: ``"SAFEWAY STORE 1234"`` -> ``"Safeway Store"``."""
    name = raw_description.split("*")[0]
    name = re.sub(r"[#\d]+", " ", name)
    return " ".join(name.split()).title()[:128] or "Unknown"


def categorize(raw_description: str) -> Categorization:
    """Rule lookup first; only unknown merchants may reach the LLM."""
    upper = raw_description.upper()
    for needle, merchant, category, is_recurring in RULES:
        if needle in upper:
            return Categorization(merchant, category, is_recurring)
    merchant = clean_merchant(raw_description)
    if settings.llm_fallback_enabled:
        category = _llm_category(raw_description)
        if category is not None:
            return Categorization(merchant, category, False)
    return Categorization(merchant, DEFAULT_CATEGORY, False)


def _llm_category(raw_description: str) -> str | None:
    """Ask the configured LLM for a category. Any failure yields ``None``."""
    prompt = (
        "Categorize this bank transaction into exactly one of: "
        f"{', '.join(c for c in CATEGORIES if c != DEFAULT_CATEGORY)}. "
        "Reply with the category name only.\n\n"
        f"Transaction: {raw_description}"
    )
    try:
        from litellm import completion

        response = completion(
            model=settings.llm_model,
            api_base=settings.ollama_api_base,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=8,
        )
        answer = (response.choices[0].message.content or "").strip().strip(".").lower()
    except Exception:
        return None
    return next((category for category in CATEGORIES if category.lower() == answer), None)
