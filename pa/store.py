"""The data directory: one text file per format, validated line edits, views, git commits."""

import datetime as dt
import difflib
import re
import subprocess
from collections import Counter
from decimal import Decimal
from pathlib import Path

from pa import dates
from pa.formats import DATE_TYPES, HINTS, TYPES, Format


TAG = re.compile(r"(?<!\S)[+@#][^\s+@#]+")  # +project @context #tag inside a line's text
RECENT_DAYS, WORDS_SHOWN = 90, 15
GREP_ALL_SHOWN = 5  # entries per file for `grep *`


def value(fields: dict, key: str) -> str | None:
    """A field of a parsed line, or else the value of a `key:value` tag in its text."""
    if key in fields:
        return fields[key]
    m = re.search(rf"(?<!\S){key}:(\S+)", fields.get("text", ""))
    return m[1] if m else None


class Rejected(Exception):
    """An edit or query that cannot be done; the message goes back to the model."""


class DataFile:
    def __init__(self, fmt: Format, path: Path):
        self.fmt, self.path = fmt, path

    def lines(self) -> list[str]:
        return self.path.read_text().splitlines() if self.path.exists() else []

    def write(self, lines: list[str]) -> None:
        self.path.write_text("".join(line + "\n" for line in lines))

    # --- edits -------------------------------------------------------------------------

    def add(self, new: list[str]) -> list[str]:
        """Insert lines (at their sort position, else at the end). Returns warnings."""
        lines, warnings = self.lines(), []
        if self.fmt.record and lines and lines[-1].strip() and self.fmt.is_header(new[0]):
            lines.append("")
        for line in new:
            warnings += self.validate(line, lines)
            lines.insert(self.position(line, lines), line)
        self.write(lines)
        return warnings

    def replace(self, old: str, new: str) -> list[str]:
        lines = self.lines()
        i = self.find(old, lines)
        del lines[i]
        warnings = self.validate(new, lines)
        lines.insert(self.position(new, lines) if self.fmt.sort else i, new)
        self.write(lines)
        return warnings

    def delete(self, old: str) -> str:
        """Delete a line; for a record header, the whole record. Returns what was deleted."""
        lines = self.lines()
        i = j = self.find(old, lines)
        j += 1
        if self.fmt.is_header(lines[i]):
            while j < len(lines) and not self.fmt.is_header(lines[j]):
                j += 1
        gone = lines[i:j]
        del lines[i:j]
        while lines and not lines[-1].strip():
            lines.pop()
        self.write(lines)
        return "\n".join(gone).strip()

    def find(self, old: str, lines: list[str]) -> int:
        """Index of the line whose text is `old`. Lines are addressed by text, never by number:
        numbers go stale after an edit and then silently hit the wrong line, while a text that does not
        match is rejected and the model corrects it."""
        for i, line in enumerate(lines):
            if line.strip() == old.strip():
                return i
        close = difflib.get_close_matches(old, lines, n=1)
        raise Rejected(f"no such line in {self.fmt.file}: {old}" + (f"\nclosest: {close[0]}" if close else ""))

    def position(self, line: str, lines: list[str]) -> int:
        """Index after the last entry that sorts before or with `line`; the end if unsorted."""
        if not self.fmt.sort:
            return len(lines)
        key, pos = self.key(line), 0
        for i, other in enumerate(lines):
            if self.fmt.parse(other) is not None and self.key(other) <= key:
                pos = i + 1
        return pos

    def key(self, line: str) -> tuple:
        fields = self.fmt.parse(line) or {}
        return tuple(str(fields.get(f, "")).casefold() for f in self.fmt.sort)

    # --- checks ------------------------------------------------------------------------

    def validate(self, line: str, others: list[str]) -> list[str]:
        """Raise Rejected if `line` breaks the grammar or a check; return warnings."""
        if self.fmt.record and not self.fmt.is_header(line):
            return []  # record bodies are free text
        fields = self.fmt.parse(line)
        if fields is None:
            why = self.fmt.mismatch(line)
            raise Rejected(f"does not match `{self.fmt.grammar}`: {line}" + (f"\n{why}" if why else ""))
        for check in self.fmt.checks:
            if problem := self.problem(check, fields, others):
                raise Rejected(f"{problem}: {line}")
        seen_tags = {t.casefold() for o in others for t in TAG.findall(o)}
        new_tags = [f"new tag {t}" for t in TAG.findall(fields.get("text", "")) if t.casefold() not in seen_tags]
        return [p for w in self.fmt.warns if (p := self.problem(w, fields, others))] + new_tags

    def problem(self, check: str, fields: dict, others: list[str]) -> str | None:
        if m := re.fullmatch(r"(\w+) = weekday\((\w+)\)", check):
            want = dates.weekday(fields[m[2]])
            return f"{m[1]} must be {want} for {fields[m[2]]}" if fields.get(m[1]) != want else None
        if m := re.fullmatch(r"(\w+) >= (\w+)", check):  # dates: ISO order is time order
            later, earlier = fields.get(m[1]), fields.get(m[2])
            return f"{m[1]} {later} is before {m[2]} {earlier}" if later and earlier and later < earlier else None
        if m := re.fullmatch(r"tag (\w+):(\w+)", check):
            tag = re.search(rf"(?<!\S){m[1]}:(\S*)", fields.get("text", ""))
            return f"{m[1]}: must be {HINTS[m[2]]}" if tag and not re.fullmatch(TYPES[m[2]], tag[1]) else None
        if m := re.fullmatch(r"(\w+): needs (\w+):", check):
            has = lambda key: re.search(rf"(?<!\S){key}:\S", fields.get("text", ""))
            return f"{m[1]}: needs {m[2]}:" if has(m[1]) and not has(m[2]) else None
        m = re.fullmatch(r"(unique|known) (\w+)", check)
        if not m:
            raise ValueError(f"{self.fmt.name}: unknown check `{check}`")
        kind, field = m[1], m[2]
        if field not in fields:
            return None
        seen = {str(f[field]).casefold() for o in others if (f := self.fmt.parse(o)) and field in f}
        this = str(fields[field]).casefold()
        if kind == "unique" and this in seen:
            return f"{field} {fields[field]} already exists"
        if kind == "known" and seen and this not in seen:
            return f"new {field} '{fields[field]}'"
        return None

    # --- reading -----------------------------------------------------------------------

    def entries(self) -> list[tuple[list[str], dict]]:
        """(lines, header fields): a line each, or a record each."""
        out = []
        for line in self.lines():
            if self.fmt.record and out and not self.fmt.is_header(line):
                out[-1][0].append(line)
            elif line.strip():
                out.append(([line], self.fmt.parse(line) or {}))
        for lines, _ in out:
            while not lines[-1].strip():
                lines.pop()
        return out

    def view(self, spec: str | None = None) -> str:
        """The entries a view shows, then what it leaves out, so the model knows what it reads."""
        shown = self.selected(spec)
        return self.render(shown) + self.left_out(spec or self.fmt.view, shown)

    def left_out(self, spec: str, shown) -> str:
        """What a view leaves out of the file, and how to see it; nothing for a whole file."""
        name, everything = self.fmt.file.removesuffix(".txt"), self.entries()
        if spec == "headers":
            if not any(len(lines) > 1 for lines, _ in everything):
                return ""
            return f"\n\n(headers only; the lines under them are left out: grep {name} WORD or view {name} all shows them)"
        if len(shown) == len(everything):
            return ""
        if m := re.fullmatch(r"\w+(?: yearly)? in (\S+)", spec):
            first, last = dates.window(m[1])
            which = (f"dated {first} to {last}" if first > dt.date.min and last < dt.date.max
                     else f"dated from {first}" if first > dt.date.min else f"dated up to {last}")
        elif m := re.fullmatch(r"(no|has) (\w+)", spec):
            which = f"those {'without' if m[1] == 'no' else 'with'} {m[2]}"
        else:
            which = spec
        return f"\n\n({len(shown)} of {len(everything)} entries: {which}; range, grep or view {name} all show the rest)"

    def selected(self, spec: str | None = None) -> list[tuple[list[str], dict]]:
        """The entries a view shows; the format's default view without a spec."""
        spec = spec or self.fmt.view
        entries = self.entries()
        if m := re.fullmatch(r"(\w+)( yearly)? in (\S+)", spec):
            entries = self.dated(entries, *dates.window(m[3]), m[1], bool(m[2]), m[3].startswith("now"))
        elif m := re.fullmatch(r"(no|has) (\w+)", spec):
            entries = [e for e in entries if (value(e[1], m[2]) is None) == (m[1] == "no")]
        elif spec == "headers":
            entries = [(lines[:1], f) for lines, f in entries]
        return entries

    def dated(self, entries, first: dt.date, last: dt.date, field: str | None = None, yearly: bool = False,
              from_now: bool = False):
        """Entries dated from `first` to `last` by `field` (a field or a `key:` tag; none: the entry's
        first date). A yearly date ('bday:1994-10-10') matches by its recurrence, which then stands in
        as the field's value. `from_now` leaves out what is already over today."""
        keep = []
        for lines, f in entries:
            v = value(f, field) if field else self.fmt.date_of(f)
            if v and yearly and re.fullmatch(r"(\d{4}|-)-\d{2}-\d{2}", v):
                v = dates.anniversary(v, first)
                f = {**f, field: v}
            if not (v and re.fullmatch(TYPES["span"], v)):
                continue
            start, end = dates.bounds(v)
            if start <= last and end >= first and not (from_now and self.over(f)):
                keep.append((lines, f))
        return keep

    def over(self, fields: dict) -> bool:
        """Has the entry ended: its last day is past, or it is today and its end (see `end`) has gone
        by. All-day entries last the whole day."""
        span = self.fmt.date_of(fields)
        if not span or dates.bounds(span)[1] != dates.today():
            return bool(span) and dates.bounds(span)[1] < dates.today()
        end = self.end(fields)
        return end is not None and end <= dates.now().strftime("%H:%M")

    def end(self, fields: dict) -> str | None:
        """When a timed entry ends: its end time, or, with only a start time, when the next timed
        entry that day starts; None for an all-day entry and for the day's last open one."""
        time, span = self.time_of(fields), self.fmt.date_of(fields)
        if not (time and span):
            return None
        if "-" in time:
            return time.split("-")[1]
        day = dates.bounds(span)[0]
        return min((t[:5] for _, f in self.entries() if (t := self.time_of(f)) and t[:5] > time
                    and (s := self.fmt.date_of(f)) and dates.bounds(s)[0] == day), default=None)

    def time_of(self, fields: dict) -> str | None:
        return next((fields[k] for k, t in self.fmt.types.items() if t in ("time", "timespan") and k in fields), None)

    def ordered(self, entries, by: list[str]):
        """Sorted by these fields (or tags) in turn; entries without one go after those with it."""
        return sorted(entries, key=lambda e: [(v is None, v or "") for v in (value(e[1], k) for k in by)])

    def peek(self, n: int) -> list[str]:
        """n first lines of the default view's entries, from the first one not yet over;
        the newest n when nothing lies ahead (logs, notes, undated files)."""
        entries = self.selected()
        today = dates.today()
        ahead = [i for i, (_, f) in enumerate(entries) if (d := self.fmt.date_of(f)) and dates.bounds(d)[1] >= today]
        start = min(ahead[0] if ahead else len(entries), max(len(entries) - n, 0))
        return [lines[0] for lines, _ in entries[start:start + n]]

    def range(self, first: str, last: str) -> str:
        if not any(t in DATE_TYPES for t in self.fmt.types.values()):
            raise Rejected(f"{self.fmt.file} has no dates")
        return self.render(self.dated(self.entries(), dates.resolve(first), dates.resolve(last)))

    def grep(self, pattern: str) -> str:
        return self.render(self.matching(pattern))

    def matching(self, pattern: str) -> list[tuple[list[str], dict]]:
        pattern = pattern.replace(r"\|", "|")  # bash habit (grep "a\|b"): alternation, not a literal |
        try:
            rx = re.compile(pattern, re.I)
        except re.error:  # not a regex: literal text, a `*` a wildcard (a shell glob: *Lauf*)
            rx = re.compile(re.escape(pattern).replace(r"\*", ".*"), re.I)
        return [e for e in self.entries() if any(rx.search(line) for line in e[0])]

    def nearest(self, entries, n: int):
        """The n entries closest to today, in file order: upcoming first, then the most recent.
        Undated files: the last n."""
        today = dates.today()
        spans = [dates.bounds(d) if (d := self.fmt.date_of(f)) else None for _, f in entries]
        if None in spans:
            return entries[-n:]
        ahead = sorted((s[0], i) for i, s in enumerate(spans) if s[1] >= today)
        past = sorted(((s[1], i) for i, s in enumerate(spans) if s[1] < today), reverse=True)
        keep = {i for _, i in (ahead + past)[:n]}
        return [e for i, e in enumerate(entries) if i in keep]

    def vocabulary(self) -> str:
        """The user's own words in this file ('word' fields such as category, and tags), most
        used in the last RECENT_DAYS first. Older words stay valid but drop out of the list,
        so it stays short however long the file grows."""
        since = dates.today() - dt.timedelta(days=RECENT_DAYS)
        words = [label for label, typ in self.fmt.types.items() if typ == "word"]
        counts: dict[str, Counter] = {}
        for _, f in self.entries():
            if (span := self.fmt.date_of(f)) and dates.bounds(span)[1] < since:
                continue
            for label in words:
                if label in f:
                    counts.setdefault(label, Counter())[f[label]] += 1
            for tag in TAG.findall(f.get("text", "")):
                counts.setdefault("tags", Counter())[tag] += 1
        return "; ".join(f"{label} " + ", ".join(f"{w} ({n})" for w, n in c.most_common(WORDS_SHOWN))
                         for label, c in counts.items())

    def render(self, entries) -> str:
        if not entries:
            return "(no entries)"
        out = ("\n\n" if self.fmt.record else "\n").join("\n".join(lines) for lines, _ in entries)
        return out + self.totals(entries)

    def totals(self, entries) -> str:
        if not self.fmt.sum:
            return ""
        amount, group = re.fullmatch(r"(\w+) by (\w+)", self.fmt.sum).groups()
        sums: dict[str, Decimal] = {}
        for _, f in entries:
            if amount in f:
                sums[f.get(group, "?")] = sums.get(f.get(group, "?"), Decimal()) + Decimal(f[amount])
        parts = [f"{k} {v:+.2f}" for k, v in sorted(sums.items())]
        return f"\n\n{amount} by {group}: " + ", ".join(parts) + f"; total {sum(sums.values(), Decimal()):+.2f}"


class Store:
    def __init__(self, root: Path, formats: dict[str, Format]):
        self.root, self.formats = root, formats

    def grep(self, pattern: str) -> str:
        """`grep * PATTERN`: matching entries in every file, at most GREP_ALL_SHOWN per file."""
        parts = []
        for name in self.formats:
            f = self.file(name)
            if hits := f.matching(pattern):
                shown = f.nearest(hits, GREP_ALL_SHOWN)
                more = f"\n({len(hits) - len(shown)} more: grep {name} {pattern})" if len(hits) > len(shown) else ""
                parts.append(f"{f.fmt.file}:\n{f.render(shown)}{more}")
        return "\n\n".join(parts) or "(no entries)"

    def file(self, name: str) -> DataFile:
        fmt = self.formats.get(name.removesuffix(".txt"))
        if fmt is None:
            raise Rejected(f"unknown file {name}; files: {', '.join(self.formats)}")
        return DataFile(fmt, self.root / fmt.file)

    def init(self) -> None:
        """Create the data directory as a git repo with an empty file per format."""
        self.root.mkdir(parents=True, exist_ok=True)
        for fmt in self.formats.values():
            (self.root / fmt.file).touch()
        if not (self.root / ".git").exists():
            self.git("init", "-q")
        self.commit("init")

    def commit(self, message: str) -> bool:
        """Commit every change to the data files and the fill state (recur.STATE), not the other files a
        shared directory holds; False if there was nothing to commit."""
        own = [fmt.file for fmt in self.formats.values()] + [".recurring"]
        self.git("add", "-A", "--", *[name for name in own if (self.root / name).exists()])
        if self.git("diff", "--cached", "--quiet", check=False).returncode == 0:
            return False
        self.git("commit", "-qm", message)
        return True

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(self.root), *args], check=check, capture_output=True, text=True)
