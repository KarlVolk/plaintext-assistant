"""Now and today, weekday names, and the date expressions used by views and `range`."""

import datetime as dt
import re

WD = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
PINNED: dt.datetime | None = None  # tests and the benchmark fix "now" here


def now() -> dt.datetime:
    return PINNED or dt.datetime.now().replace(second=0, microsecond=0)


def today() -> dt.date:
    return now().date()


def daypart(t: dt.datetime) -> str:
    """morning (5-12), afternoon (12-17), evening (17-22) or night: "22:11" alone leaves the
    model to work out that the day is over."""
    for until, part in ((5, "night"), (12, "morning"), (17, "afternoon"), (22, "evening")):
        if t.hour < until:
            return part
    return "night"


def bounds(span: str) -> tuple[dt.date, dt.date]:
    """First and last day of a `date` or `date..date`."""
    first, _, last = span.partition("..")
    return dt.date.fromisoformat(first), dt.date.fromisoformat(last or first)


def weekday(span: str) -> str:
    """'2026-10-07' -> 'We', '2026-10-20..2026-10-24' -> 'Tu-Sa'."""
    return "-".join(WD[dt.date.fromisoformat(d).weekday()] for d in span.split(".."))


def resolve(expr: str) -> dt.date:
    """'2026-10-07', 'today', 'now', '-7d' or '+2w' -> a date."""
    if expr in ("today", "now"):
        return today()
    if m := re.fullmatch(r"([+-]?\d+)([dw])", expr):
        return today() + dt.timedelta(days=int(m[1]) * (7 if m[2] == "w" else 1))
    try:
        return dt.date.fromisoformat(expr)
    except ValueError:
        raise ValueError(f"not a date: {expr} (use YYYY-MM-DD, today, -7d, +2w)") from None


def describe(exprs: list[str]) -> str:
    """The `date` command: '+6w' -> 'Fr 2026-11-20, in 42 days'; two dates -> the days between."""
    if len(exprs) not in (1, 2):
        raise ValueError("usage: date EXPR [EXPR]")
    days = [resolve(e) for e in exprs]
    named = [f"{WD[d.weekday()]} {d}" for d in days]
    if len(days) == 2:
        n = (days[1] - days[0]).days
        return f"{named[0]} to {named[1]}: {n} day{'s' * (n != 1)}"
    n = (days[0] - today()).days
    return f"{named[0]}, " + ("today" if n == 0 else f"in {n} day{'s' * (n != 1)}" if n > 0 else f"{-n} day{'s' * (n != -1)} ago")


def window(expr: str) -> tuple[dt.date, dt.date]:
    """'-7d..+30d', '..+3d' (open start), 'today' or 'month' (the current one) -> (first, last) day."""
    if expr == "today":
        return today(), today()
    if expr == "month":
        first = today().replace(day=1)
        following = (first + dt.timedelta(days=32)).replace(day=1)
        return first, following - dt.timedelta(days=1)
    first, last = expr.split("..")
    return resolve(first) if first else dt.date.min, resolve(last) if last else dt.date.max


def anniversary(value: str, first: dt.date) -> str:
    """The first recurrence of a yearly date ('1994-10-10' or '--10-10') on or after `first`."""
    month, day = int(value[-5:-3]), int(value[-2:])
    for year in (first.year, first.year + 1):
        try:
            d = dt.date(year, month, day)
        except ValueError:  # 29 February
            d = dt.date(year, 2, 28)
        if d >= first:
            return d.isoformat()
    raise AssertionError
