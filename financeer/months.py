"""Calendar months the app offers.

Only full months count: a month is offered when the synced history starts on
or before its first day. The current, in-progress month is always offered and
shows live.
"""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Month:
    value: str  # "2026-11"
    label: str  # "November 2026"
    current: bool


def month_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def offered_months(history_start: str | None, today: date) -> list[Month]:
    """Full months from the start of history up to the current month, newest first."""
    current = date(today.year, today.month, 1)
    full_months = []
    if history_start:
        start = date.fromisoformat(history_start)
        month = start if start.day == 1 else _next_month(start.replace(day=1))
        while month < current:
            full_months.append(month)
            month = _next_month(month)
    months = [current] + full_months[::-1]
    return [Month(month_of(m), m.strftime("%B %Y"), m == current) for m in months]


def _next_month(first_day: date) -> date:
    if first_day.month == 12:
        return date(first_day.year + 1, 1, 1)
    return date(first_day.year, first_day.month + 1, 1)


def shown_month(offered: list[Month], asked: str | None) -> str:
    """The month a page shows: `asked` ("YYYY-MM") when it is offered, else the
    default, the current month (a month that isn't full, or has no history,
    is never shown)."""
    values = [m.value for m in offered]
    return asked if asked in values else values[0]
