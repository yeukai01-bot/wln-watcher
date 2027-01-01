"""Bank holidays in England and Wales. Used so the radar sends no email on them.

The dates are worked out from the standing rules, so nothing needs updating each year and there is
no website to depend on at send time. One-off or moved bank holidays (a coronation, for example)
are announced by the government: add them to EXTRA, or to REMOVED if a usual date is moved.
"""
from __future__ import annotations

from datetime import date, timedelta

EXTRA: set[date] = set()
REMOVED: set[date] = set()


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    n = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * n) // 451
    month, day = divmod(h + n - 7 * m + 114, 31)
    return date(y, month, day + 1)


def _first_monday(y: int, month: int) -> date:
    d = date(y, month, 1)
    return d + timedelta(days=-d.weekday() % 7)


def _last_monday(y: int, month: int) -> date:
    d = date(y, month, 31)   # only used for May and August
    return d - timedelta(days=d.weekday())


def for_year(y: int) -> set[date]:
    easter = _easter(y)
    days = {easter - timedelta(days=2), easter + timedelta(days=1),
            _first_monday(y, 5), _last_monday(y, 5), _last_monday(y, 8)}
    # A fixed holiday that falls on a weekend moves to the next weekday that is not already one.
    for d in (date(y, 1, 1), date(y, 12, 25), date(y, 12, 26)):
        if d.weekday() >= 5:
            while d.weekday() >= 5 or d in days or d in (date(y, 12, 25), date(y, 12, 26)):
                d += timedelta(days=1)
        days.add(d)
    return days


def is_bank_holiday(d: date) -> bool:
    return d in EXTRA or (d in for_year(d.year) and d not in REMOVED)


def is_working_day(d: date) -> bool:
    return d.weekday() < 5 and not is_bank_holiday(d)


def working_days_since(start: date, today: date) -> int:
    """Working days after start, up to and including today. 0 when today is start or earlier."""
    return sum(is_working_day(start + timedelta(days=n)) for n in range(1, (today - start).days + 1))
