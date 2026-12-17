"""Deterministic alert rules and the SQL that feeds them, behind ``/api/alerts``.

Every rule is a pure function over ``Transaction`` rows so it can be tested
without a database; ``collect_drafts`` loads the rows for one user and runs them.
"""

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Account, Alert, Budget, Transaction

# A category spending more than 30% above its previous-three-months average is a spike.
SPIKE_MONTHS = 3
SPIKE_FACTOR = Decimal("1.3")
# The same amount charged twice to one account inside this window is a duplicate.
DUPLICATE_WINDOW_DAYS = 2
# Duplicates are looked for in the current and the previous month.
DUPLICATE_LOOKBACK_MONTHS = 1
# A recurring charge expected again within this many days is an upcoming renewal.
RENEWAL_WINDOW_DAYS = 7


@dataclass(frozen=True)
class AlertDraft:
    """One anomaly a rule found. ``title`` is what makes a draft unique."""

    alert_type: str
    title: str
    details: str


def _month_start(day: date, offset: int = 0) -> date:
    """First day of the month ``offset`` months away from ``day``'s month."""
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _next_month(day: date) -> date:
    """Same day next month, clamped to the last day of a shorter month."""
    first = _month_start(day, 1)
    return first.replace(day=min(day.day, monthrange(first.year, first.month)[1]))


def spending_spikes(
    current: dict[str, Decimal], previous: dict[str, Decimal], month: str
) -> list[AlertDraft]:
    """Categories whose ``month`` debit total is over 30% above their three-month average."""
    drafts = []
    for category, total in sorted(current.items()):
        average = previous.get(category, Decimal("0")) / SPIKE_MONTHS
        if average <= 0 or total <= average * SPIKE_FACTOR:
            continue
        increase = (total / average - 1) * 100
        drafts.append(
            AlertDraft(
                alert_type="spending_spike",
                title=f"Spending spike in {month}: {category}",
                details=(
                    f"{category} spend of ${total:,.2f} in {month} is {increase:.1f}% above "
                    f"the {SPIKE_MONTHS}-month average of ${average:,.2f}."
                ),
            )
        )
    return drafts


def duplicate_charges(charges: list[Transaction]) -> list[AlertDraft]:
    """The same amount charged twice by one merchant to one account within 48 hours."""
    by_charge: dict[tuple[int, str, Decimal], list[Transaction]] = defaultdict(list)
    for charge in charges:
        by_charge[(charge.account_id, charge.merchant, charge.amount)].append(charge)

    drafts = []
    for (account_id, merchant, amount), group in sorted(by_charge.items()):
        ordered = sorted(group, key=lambda charge: charge.date)
        for first, second in zip(ordered, ordered[1:]):
            if (second.date - first.date).days > DUPLICATE_WINDOW_DAYS:
                continue
            drafts.append(
                AlertDraft(
                    alert_type="duplicate_charge",
                    title=f"Duplicate charge: {merchant} ${amount:,.2f} on {second.date}",
                    details=(
                        f"{merchant} charged ${amount:,.2f} to account {account_id} on both "
                        f"{first.date} and {second.date}."
                    ),
                )
            )
    return drafts


def recurring_renewals(charges: list[Transaction], today: date) -> list[AlertDraft]:
    """Recurring charges whose next expected charge (last date + 1 month) is within a week."""
    latest: dict[tuple[int, str, Decimal], Transaction] = {}
    for charge in charges:
        key = (charge.account_id, charge.merchant, charge.amount)
        if key not in latest or charge.date > latest[key].date:
            latest[key] = charge

    drafts = []
    for (account_id, merchant, amount), charge in sorted(latest.items()):
        expected = _next_month(charge.date)
        if not 0 <= (expected - today).days <= RENEWAL_WINDOW_DAYS:
            continue
        drafts.append(
            AlertDraft(
                alert_type="recurring_subscription",
                title=f"Upcoming renewal: {merchant} ${amount:,.2f} on {expected}",
                details=(
                    f"{merchant} (${amount:,.2f} on account {account_id}) was last charged "
                    f"{charge.date}; the next charge is expected {expected}."
                ),
            )
        )
    return drafts


def budget_exceeded(
    spending: dict[str, Decimal], limits: dict[str, Decimal], month: str
) -> list[AlertDraft]:
    """Budgets of ``month`` that the spending of the month has already gone over."""
    drafts = []
    for category, limit in sorted(limits.items()):
        total = spending.get(category, Decimal("0"))
        if limit <= 0 or total <= limit:
            continue
        drafts.append(
            AlertDraft(
                alert_type="budget_exceeded",
                title=f"Budget exceeded in {month}: {category}",
                details=(
                    f"{category} spend of ${total:,.2f} in {month} is over the "
                    f"${limit:,.2f} budget."
                ),
            )
        )
    return drafts


async def _debits(
    session: AsyncSession, user_id: str, since: date | None = None, recurring_only: bool = False
) -> list[Transaction]:
    """The user's debit transactions, optionally from ``since`` and/or recurring only."""
    stmt = (
        select(Transaction)
        .join(Account, Account.id == Transaction.account_id)
        .where(Account.user_id == user_id, Transaction.tx_type == "debit")
        .order_by(Transaction.date, Transaction.id)
    )
    if since is not None:
        stmt = stmt.where(Transaction.date >= since)
    if recurring_only:
        stmt = stmt.where(Transaction.is_recurring.is_(True))
    return list((await session.scalars(stmt)).all())


async def _spend_by_category(
    session: AsyncSession, user_id: str, start: date, end: date
) -> dict[str, Decimal]:
    """Debit spend per category between ``start`` and ``end``."""
    rows = (
        await session.execute(
            select(Transaction.category, func.sum(Transaction.amount))
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Account.user_id == user_id,
                Transaction.tx_type == "debit",
                Transaction.date >= start,
                Transaction.date < end,
            )
            .group_by(Transaction.category)
        )
    ).all()
    return {category: total for category, total in rows}


async def collect_drafts(session: AsyncSession, user_id: str, today: date) -> list[AlertDraft]:
    """Every anomaly the rules find for one user as of ``today``."""
    month = today.strftime("%Y-%m")
    month_start = _month_start(today)
    spending = await _spend_by_category(session, user_id, month_start, _month_start(today, 1))
    previous = await _spend_by_category(
        session, user_id, _month_start(today, -SPIKE_MONTHS), month_start
    )
    charges = await _debits(session, user_id, since=_month_start(today, -DUPLICATE_LOOKBACK_MONTHS))
    recurring = await _debits(session, user_id, recurring_only=True)
    budgets = (
        await session.scalars(
            select(Budget).where(Budget.user_id == user_id, Budget.month == month)
        )
    ).all()
    limits = {budget.category: budget.monthly_limit for budget in budgets}
    return [
        *spending_spikes(spending, previous, month),
        *duplicate_charges(charges),
        *recurring_renewals(recurring, today),
        *budget_exceeded(spending, limits, month),
    ]


async def list_alerts(
    session: AsyncSession, user_id: str, unread_only: bool = False
) -> list[Alert]:
    """The user's alerts, newest first."""
    stmt = select(Alert).where(Alert.user_id == user_id)
    if unread_only:
        stmt = stmt.where(Alert.is_read.is_(False))
    stmt = stmt.order_by(Alert.created_at.desc(), Alert.id.desc())
    # populate_existing: rows just inserted by run_scan still carry unloaded server defaults.
    stmt = stmt.execution_options(populate_existing=True)
    return list((await session.scalars(stmt)).all())


async def run_scan(session: AsyncSession, user_id: str, today: date) -> list[Alert]:
    """Store the alerts of one scan, skipping the ones already stored, and return them all."""
    drafts = await collect_drafts(session, user_id, today)
    stored = {
        (alert.alert_type, alert.title)
        for alert in (await session.scalars(select(Alert).where(Alert.user_id == user_id))).all()
    }
    new_alerts = []
    for draft in drafts:
        key = (draft.alert_type, draft.title)
        if key in stored:
            continue  # an earlier scan already raised this anomaly
        stored.add(key)
        new_alerts.append(
            Alert(
                user_id=user_id,
                alert_type=draft.alert_type,
                title=draft.title,
                details=draft.details,
            )
        )
    if new_alerts:
        session.add_all(new_alerts)
        await session.commit()
    return await list_alerts(session, user_id)


async def mark_read(session: AsyncSession, user_id: str, alert_id: int) -> Alert | None:
    """Mark one of the user's alerts as read. ``None`` when the user has no such alert."""
    alert = await session.get(Alert, alert_id)
    if alert is None or alert.user_id != user_id:
        return None
    if not alert.is_read:
        alert.is_read = True
        await session.commit()
    return alert
