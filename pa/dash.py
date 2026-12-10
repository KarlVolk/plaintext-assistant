"""The dashboard: the `panel:` lines of the files config.toml names, in that order. `build` picks
the entries (plain data, for any screen); `text` lays them out for a terminal.

A panel shows its view's entries, sorted `by` and cut to `top`, as the `show` fields. Dates read
relative to today. A panel that filters on a date it does not show is grouped under that date
(Today, Tomorrow, We 10-14). A panel with
`ticked` is a checklist: open entries marked -, the ticked ones ✓ after the cut. A panel with
nothing to show is left out.

Each row has a level of attention: running (an appointment, in blue: you are in it) and overdue
(in orange: act), then in falling brightness today (the next appointment, due today), normal,
later (another day) and done (ticked, struck through).

An appointment with only a start time lasts until the next one that day starts (DataFile.end);
that end is shown, faint, as an assumption rather than an entry. The day's
last such appointment has none and stays open.
"""

import datetime as dt
import re
from dataclasses import dataclass, field

from pa import dates, palette
from pa.formats import TYPES, Format
from pa.palette import BOLD, FAINT, ITALIC, RESET, STRIKE
from pa.store import TAG, DataFile, Store, value

KEY_TAG = re.compile(r"(?<!\S)[a-zA-Z]+:\S+")  # where:FU, due:2026-10-13
TITLE, HEADING = BOLD + palette.TOP, palette.DARK  # a day's heading; today's is as bright as its rows (normal)


def levels() -> dict[str, str]:
    """Each level of attention's colour; running and overdue as config.toml may set them."""
    return {"running": BOLD + palette.ACTIVE, "overdue": BOLD + palette.ATTENTION,
            "today": palette.BRIGHT, "normal": palette.NORMAL, "later": palette.DARK, "done": palette.DARK}


# A file's lines highlighted by their grammar, on the gray ladder: a field's brightness by how much it
# tells (time, amount, priority, name bright; date, category mid; weekday, scope dark), the text the
# terminal's own; the tags in a text italic in one muted colour, as the one thing looked for at a glance.
HUES = {"date": palette.MID, "wd": palette.LOW, "time": palette.HIGH, "amount": palette.BRIGHT,
        "prio": BOLD + palette.BRIGHT, "word": palette.MID, "qty": palette.HIGH, "weeks": palette.MID,
        "name": BOLD + palette.BRIGHT, "scope": palette.LOW, "tag": ITALIC + palette.TAG}
BASE = {"span": "date", "days": "wd", "timespan": "time"}
HUES |= {t: HUES[b] for t, b in BASE.items()}
ANSI = re.compile(r"\033\[[0-9;]*m")


@dataclass
class Row:
    cells: list[tuple[str, str]]  # (type, text) per shown field; the type is there for highlighting
    level: str = "normal"  # running, overdue, today, normal, later or done
    mark: str = ""  # - or ✓ in a checklist
    implied: str = ""  # an end not in the file (-16:30, the next appointment's start), shown faint


@dataclass
class Group:
    heading: str  # the day, or "" for a panel that is not grouped
    rows: list[Row] = field(default_factory=list)


@dataclass
class Block:
    title: str
    groups: list[Group]


def build(store: Store, names: list[str]) -> list[Block]:
    blocks = []
    for name in names:
        f = store.file(name)
        for panel in f.fmt.panels:
            entries = f.ordered(f.selected(panel.view), panel.by)[:panel.top]
            ticked = f.selected(panel.ticked) if panel.ticked else []
            if entries or ticked:
                blocks.append(Block(panel.title, groups(f, panel, [fields for _, fields in entries]) + done(f, panel, ticked)))
    return blocks


def groups(f: DataFile, panel, entries: list[dict]) -> list[Group]:
    m = re.fullmatch(r"(\w+)(?: yearly)? in (\S+)", panel.view)
    mark = "-" if panel.ticked else ""
    if not m or m[1] in panel.show:
        return [Group("", [row(f, panel.show, fields, mark) for fields in entries])] if entries else []
    first, now = dates.window(m[2])[0], dates.now()
    out, rows, upcoming = [], [], None
    for fields in entries:
        day = max(dates.bounds(value(fields, m[1]))[0], first)  # what began earlier counts from the window's start
        r = row(f, panel.show, fields, mark)
        begins = start(f, fields)
        if (time := f.time_of(fields)) and "-" not in time and (end := f.end(fields)):
            cells = [(t, f"{c}-{end}" if t == "timespan" and c else c) for t, c in r.cells]
            if cells != r.cells:  # the time is shown
                r.cells, r.implied = cells, f"-{end}"
        if day > now.date():
            r.level = "later"
        elif begins and begins <= now and not f.over(fields):
            r.level = "running"
        elif begins and begins > now and not upcoming:
            r.level, upcoming = "today", (r, begins)
        if not out or out[-1].heading != heading(day):
            out.append(Group(heading(day)))
        out[-1].rows.append(r)
        rows.append(r)
    if upcoming:  # the countdown to the next appointment, a column of its own
        for r in rows:
            r.cells.append(("until", until(upcoming[1]) if r is upcoming[0] else ""))
    return out


def done(f: DataFile, panel, ticked) -> list[Group]:
    """The ticked entries: their text only, struck through."""
    rows = [Row([(t, c if t == "text" else "") for t, c in row(f, panel.show, fields).cells], "done", "✓")
            for _, fields in ticked]
    return [Group("", rows)] if rows else []


def row(f: DataFile, show: list[str], fields: dict, mark: str = "") -> Row:
    cells, level = [], "normal"
    for key in show:
        typ, v = f.fmt.types.get(key, "tag"), value(fields, key) or ""
        if re.fullmatch(TYPES["span"], v):
            day = dates.bounds(v)[0]
            v = when(day)
            if day < dates.today():
                level = "overdue"
            elif day == dates.today() and level == "normal":
                level = "today"
        elif typ == "name":
            v = v.removesuffix(":")
        elif typ == "text":
            v = " ".join(KEY_TAG.sub("", TAG.sub("", v)).split())
        cells.append((typ, v))
    return Row(cells, level, mark)


def start(f: DataFile, fields: dict) -> dt.datetime | None:
    """When a timed entry begins (on its first day)."""
    time, span = f.time_of(fields), f.fmt.date_of(fields)
    if not (time and span):
        return None
    return dt.datetime.combine(dates.bounds(span)[0], dt.time.fromisoformat(time.split("-")[0]))


def until(begins: dt.datetime) -> str:
    n = int((begins - dates.now()).total_seconds() // 60)
    return f"in {n} min" if n < 60 else f"in {n // 60}:{n % 60:02d} h"


def when(day: dt.date) -> str:
    n = (day - dates.today()).days
    if n in (-1, 0, 1):
        return ["yesterday", "today", "tomorrow"][n + 1]
    return dates.WD[day.weekday()] + ("" if 1 < n < 7 else f" {day:%m-%d}")


def heading(day: dt.date) -> str:
    n = (day - dates.today()).days
    return {0: "Today", 1: "Tomorrow"}.get(n, f"{dates.WD[day.weekday()]} {day:%m-%d}")


def text(blocks: list[Block], width: int, color: bool = False) -> str:
    """Columns before a row's text are left-aligned, the text takes the room left over (wrapped,
    indented under itself), columns after it are right-aligned at the edge of its first line.
    Columns empty in every row go."""
    paint = lambda s, code: f"{code}{s}{RESET}" if color else s
    lines = []
    for block in blocks:
        rows = [r for g in block.groups for r in g.rows]
        types = [t for t, _ in rows[0].cells]
        flex = types.index("text") if "text" in types else 0
        widths = [max(len(r.cells[i][1]) for r in rows) for i in range(len(types))]
        lines += [""] * bool(lines) + [paint(block.title.upper(), TITLE)]
        for g in block.groups:
            if g.heading:
                lines.append(paint(f" {g.heading}", palette.NORMAL if g.heading == heading(dates.today()) else HEADING))
            for r in g.rows:
                lines += [tint(line, r.level, color, r.implied) for line in layout(r, widths, flex, width)]
    return "\n".join(lines)


def tint(line: str, level: str, color: bool, implied: str = "") -> str:
    """A row's line in its level's colour, an implied end faint in it; a done one struck through
    from its text on, so the strike runs neither through the indent nor through the mark."""
    if not color:
        return line
    if level != "done":
        if implied:
            line = line.replace(implied, f"{FAINT}{implied}{RESET}{levels()[level]}", 1)
        return f"{levels()[level]}{line}{RESET}"
    i = len(line) - len(line.lstrip().removeprefix("✓").lstrip())
    return f"{levels()[level]}{line[:i]}{STRIKE}{line[i:]}{RESET}"


def layout(r: Row, widths: list[int], flex: int, width: int) -> list[str]:
    cells = [c for _, c in r.cells]
    left = [c.ljust(w) for c, w in zip(cells[:flex], widths[:flex]) if w]
    right = [c.rjust(w) for c, w in zip(cells[flex + 1:], widths[flex + 1:]) if w]
    margin = "  " + (r.mark + " " if r.mark else "")
    room = max(width - len(margin) - sum(len(c) + 2 for c in left + right), 1)
    full = room + sum(len(c) + 2 for c in right)
    parts = wrap(cells[flex], room if any(cells[flex + 1:]) else full, full)
    indent = " " * (len(margin) + sum(len(c) + 2 for c in left))
    return [(margin + "  ".join(left + [parts[0].ljust(room)] + right)).rstrip()] + [indent + p for p in parts[1:]]


def highlight(fmt: Format, line: str) -> str:
    """The line with each field in its type's colour, the tags in a text too; a line that does not
    parse (a note's body) only its tags."""
    hues, texts = [""] * len(line), [(0, len(line))]
    for form in fmt.forms:
        if m := form.regex.fullmatch(line + " "):
            texts = [m.span(k) for k, typ in form.types.items() if typ == "text" and m[k]]
            for label, typ in form.types.items():
                if m[label] and typ != "text":
                    hues[m.start(label):m.end(label)] = [HUES[typ]] * (m.end(label) - m.start(label))
            break
    for first, last in texts:
        for t in (*TAG.finditer(line, first, last), *KEY_TAG.finditer(line, first, last)):
            hues[t.start():t.end()] = [HUES["tag"]] * (t.end() - t.start())
    out, i = "", 0
    for word in re.finditer(r"\S+", line):
        out += line[i:word.start()]
        hue = hues[word.start()]
        out += f"{hue}{word[0]}{RESET}" if hue else word[0]
        i = word.end()
    return out


def wrap(text: str, first: int, rest: int) -> list[str]:
    """Words onto lines of `first` columns, then `rest` (the lines below run under the right
    columns too). A word longer than a line stays whole."""
    lines = [""]
    for word in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > (first if len(lines) == 1 else rest):
            lines.append(word)
        else:
            lines[-1] = f"{lines[-1]} {word}".lstrip()
    return lines
