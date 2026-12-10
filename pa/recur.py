"""Recurring events: the rules in recurring.txt, written out into agenda.txt by code.

Each rule is filled through the end of next week, and at least through its next two
occurrences, so a rule weeks apart shows up too. What is filled is kept in `.recurring` in the
data directory, one line per rule: the last day filled, then the rule. A day once filled is
never filled again, so an occurrence the user deleted or moved stays that way.

An agenda line that is exactly a rule's occurrence is untouched. When a rule is changed or
deleted, its untouched future occurrences go with it; edited ones stay, as do past ones.
An occurrence that would overlap a timed appointment is skipped.
"""

import datetime as dt
import re

from pa import dates
from pa.store import Store

STATE = ".recurring"
TAGS = re.compile(r"(?<!\S)(every|from|until):(\S+)")
MIN_OCCURRENCES = 2
SEARCH_DAYS = 2 * 366  # how far ahead a sparse rule's next occurrences are looked for


def weekdays(days: str) -> set[int]:
    """'Mo-Fr,Su' -> {0, 1, 2, 3, 4, 6}. A range may wrap: 'Sa-Mo'."""
    out = set()
    for part in days.split(","):
        first, _, last = part.partition("-")
        i, j = dates.WD.index(first), dates.WD.index(last or first)
        out |= {(i + k) % 7 for k in range((j - i) % 7 + 1)}
    return out


class Rule:
    def __init__(self, fields: dict):
        tags = dict(TAGS.findall(fields["text"]))
        self.days = weekdays(fields["days"])
        self.timespan = fields.get("timespan")
        self.text = " ".join(TAGS.sub("", fields["text"]).split())
        self.every = int(tags.get("every", "1w")[:-1])
        self.start = dt.date.fromisoformat(tags["from"]) if "from" in tags else None
        self.until = dt.date.fromisoformat(tags["until"]) if "until" in tags else None

    def occurs(self, day: dt.date) -> bool:
        if day.weekday() not in self.days or (self.start and day < self.start) or (self.until and day > self.until):
            return False
        if self.every == 1:
            return True
        monday = self.start - dt.timedelta(days=self.start.weekday())
        return (day - monday).days // 7 % self.every == 0

    def occurrence(self, day: dt.date) -> str:
        return " ".join([day.isoformat(), dates.WD[day.weekday()], *([self.timespan] if self.timespan else []), self.text])

    def between(self, first: dt.date, last: dt.date) -> list[dt.date]:
        return [d for d in days(first, last) if self.occurs(d)]

    def target(self, today: dt.date) -> dt.date:
        """The last day to fill: the end of next week, or the next occurrences if later."""
        end = today + dt.timedelta(days=13 - today.weekday())
        upcoming = self.between(today, today + dt.timedelta(days=SEARCH_DAYS))[:MIN_OCCURRENCES]
        return max([end, *upcoming])


def days(first: dt.date, last: dt.date) -> list[dt.date]:
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def minutes(timespan: str) -> tuple[int, int]:
    """'12:00-12:45' -> (720, 765); an open end is a point: '09:00' -> (540, 540)."""
    times = [int(t[:2]) * 60 + int(t[3:]) for t in timespan.split("-")]
    return times[0], times[-1]


def clash(line: str, lines: list[str], parse) -> str | None:
    """The agenda line a new occurrence would overlap: a timed one on the same day (all-day
    entries never block), or the same line already there."""
    if line in lines:
        return line
    fields = parse(line)
    if "timespan" not in fields:
        return None
    day, (a0, a1) = dates.bounds(fields["span"])[0], minutes(fields["timespan"])
    for other in lines:
        f = parse(other)
        if not f or "timespan" not in f:
            continue
        (first, last), (b0, b1) = dates.bounds(f["span"]), minutes(f["timespan"])
        if first <= day <= last and (a0 < b1 and b0 < a1 or a0 == b0):
            return other
    return None


def sync(store: Store) -> list[str]:
    """Bring agenda.txt up to date with recurring.txt. Returns what changed, one line each."""
    agenda, source = store.file("agenda"), store.file("recurring")
    parse = agenda.fmt.parse
    state_path = store.root / STATE
    state = {}
    for line in state_path.read_text().splitlines() if state_path.exists() else []:
        filled, _, rule = line.partition(" ")
        state[rule] = dt.date.fromisoformat(filled)
    rules = {line.strip(): Rule(f) for line in source.lines() if (f := source.fmt.parse(line))}
    today, lines, out = dates.today(), agenda.lines(), []

    for text, filled in state.items():
        if text not in rules and (f := source.fmt.parse(text)):
            rule = Rule(f)
            gone = {rule.occurrence(d) for d in rule.between(today, filled)}
            out += [f"- {l}" for l in lines if l in gone]
            lines = [l for l in lines if l not in gone]

    added, new_state = [], {}
    for text, rule in rules.items():
        first = max(today, state[text] + dt.timedelta(days=1)) if text in state else today
        last = rule.target(today)
        for day in rule.between(first, last):
            line = rule.occurrence(day)
            if other := clash(line, lines + added, parse):
                out += [f"skipped {line} (overlaps {other})"] if other != line else []
            else:
                added.append(line)
                out.append(f"+ {line}")
        new_state[text] = max(last, state.get(text, last))

    if out:
        agenda.write(lines)
        agenda.add(added)
    if new_state != state:
        state_path.write_text("".join(f"{d} {r}\n" for r, d in new_state.items()))
    return out
