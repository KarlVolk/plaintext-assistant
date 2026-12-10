"""Format definitions: read a formats/<name>.md preamble and match lines against its grammar.

The preamble language is specified in formats/README.md.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from pa.dates import WD

FORMATS_DIR = Path(__file__).resolve().parent.parent / "formats"  # config.toml's `formats` sets it

_D = r"\d{4}-\d{2}-\d{2}"
_T = r"\d{2}:\d{2}"
_W = f"(?:{'|'.join(WD)})"
TYPES = {
    "date": _D,
    "span": rf"{_D}(?:\.\.{_D})?",
    "wd": rf"{_W}(?:-{_W})?",
    "days": rf"{_W}(?:-{_W})?(?:,{_W}(?:-{_W})?)*",
    "time": _T,
    "timespan": rf"{_T}(?:-{_T})?",
    "amount": r"[+-]\d+\.\d{2}",
    "prio": r"\([A-C]\)",
    "word": r"[a-z\u00df-\u00f6\u00f8-\u00ff0-9-]+",  # lowercase, Latin-1 letters included
    "qty": r"\d+(?:\.\d+)?[a-zA-Z%]+",
    "weeks": r"\d+w",
    "name": r"[^:]+:",
    "scope": r"\[(?:\*|[a-z]+(?:,[a-z]+)*)\]",
    "text": r".+?",
}
DATE_TYPES = ("date", "span")
HINTS = {  # what a type looks like, for error messages
    "date": "a date YYYY-MM-DD",
    "span": "a date YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD",
    "wd": f"a weekday {' '.join(WD)} (range: {WD[1]}-{WD[5]})",
    "days": f"weekdays: {WD[0]}, {WD[0]}-{WD[4]} or {WD[0]},{WD[3]}",
    "time": "a time HH:MM",
    "timespan": "a time HH:MM or HH:MM-HH:MM",
    "amount": "a signed amount with two decimals, e.g. -12.50",
    "prio": "(A), (B) or (C)",
    "word": "one lowercase word",
    "qty": "a number glued to its unit, e.g. 8.2km",
    "weeks": "a number of weeks, e.g. 2w",
    "name": "a name ending with a colon",
    "scope": "[file], [file,file] or [*]",
    "text": "text",
}


@dataclass
class Form:
    """One alternative of a grammar, compiled. Matched against `line + " "`."""

    regex: re.Pattern
    types: dict[str, str]  # field label -> type
    repeated: set[str]
    literal: str | None  # leading literal token, e.g. "##" for note headers
    steps: list[tuple[str, re.Pattern]]  # per token: what it expects, the regex up to and including it


def compile_form(form: str) -> Form:
    rx, types, repeated, literal, steps = "", {}, set(), None, []
    for i, tok in enumerate(form.split()):
        optional = tok.startswith("[") and tok.endswith("]")
        tok = tok.strip("[]")
        if tok.startswith('"'):
            piece, expected = re.escape(tok.strip('"')), tok
            literal = tok.strip('"') if i == 0 else literal
        else:
            label, _, typ = tok.rstrip("*+").partition("=")
            types[label] = typ or label
            expected = HINTS[types[label]] + (f" ({label})" if typ else "")
            if tok[-1] in "*+":
                repeated.add(label)
                rx += rf"(?P<{label}>(?:{TYPES[types[label]]} ){tok[-1]})"
                steps.append((expected, re.compile(rx)))
                continue
            piece = rf"(?P<{label}>{TYPES[types[label]]})"
        rx += f"(?:{piece} )?" if optional else f"{piece} "
        steps.append((expected, re.compile(rx)))
    return Form(re.compile(rx), types, repeated, literal, steps)


@dataclass
class Panel:
    """`panel: TITLE: VIEW[, by FIELD ...][, top N], show FIELD ...[, ticked VIEW]` — how a file
    appears on the dashboard."""

    title: str
    view: str  # in the view language of `view:`
    by: list[str]
    top: int | None
    show: list[str]
    ticked: str | None = None  # entries done lately, after the cut: the panel is then a checklist


def parse_panel(spec: str) -> Panel:
    title, _, rest = spec.partition(": ")
    view, by, top, show, ticked = "all", [], None, [], None
    for clause in rest.split(", "):
        word, _, arg = clause.partition(" ")
        if word == "by":
            by = arg.split()
        elif word == "top":
            top = int(arg)
        elif word == "show":
            show = arg.split()
        elif word == "ticked":
            ticked = arg
        else:
            view = clause
    return Panel(title, view, by, top, show, ticked)


@dataclass
class Format:
    name: str
    file: str
    grammar: str
    forms: list[Form]
    record: bool  # multi-line records (header + body) instead of one entry per line
    sort: list[str]
    view: str
    sum: str | None
    checks: list[str]
    warns: list[str]
    panels: list[Panel]
    prose: str  # what the model gets; the preamble stripped

    @property
    def types(self) -> dict[str, str]:
        return {k: v for form in self.forms for k, v in form.types.items()}

    def parse(self, line: str) -> dict | None:
        """Fields of `line` under the first matching form (repeated fields as lists), or None."""
        for form in self.forms:
            if m := form.regex.fullmatch(line.strip() + " "):
                fields = {k: v.strip() for k, v in m.groupdict().items() if v}
                for k in form.repeated & fields.keys():
                    fields[k] = fields[k].split()
                return fields
        return None

    def mismatch(self, line: str) -> str:
        """Why `line` does not parse: where it stops matching, and what the grammar expects
        there, for the line form that gets furthest."""
        s, best, why = line.strip() + " ", -1, ""
        for form in self.forms:
            end = 0
            for expected, rx in form.steps:
                if not (m := rx.match(s)):
                    if end > best:
                        best, why = end, f"at `{s[end:].strip()}`: expected {expected}"
                    break
                end = m.end()
        return why

    def is_header(self, line: str) -> bool:
        """For record formats: does this line start a record?"""
        lit = self.forms[0].literal
        return self.record and (line.startswith(lit + " ") if lit else self.parse(line) is not None)

    def date_of(self, fields: dict) -> str | None:
        """The entry's first date or span field, which `range` and date views filter on."""
        types = self.types
        return next((v for k, v in fields.items() if types.get(k) in DATE_TYPES), None)


def load(path: Path) -> Format:
    head, prose = path.read_text().removeprefix("---\n").split("\n---\n", 1)
    meta: dict[str, list[str]] = {}
    for line in head.splitlines():
        key, _, value = line.partition(": ")
        meta.setdefault(key, []).append(value)
    first = lambda key, default=None: meta.get(key, [default])[0]
    grammar = first("line") or first("record")
    return Format(
        name=path.stem,
        file=first("file"),
        grammar=grammar,
        forms=[compile_form(f) for f in grammar.split(" | ")],
        record="record" in meta,
        sort=first("sort", "").split(),
        view=first("view", "all"),
        sum=first("sum"),
        checks=meta.get("check", []),
        warns=meta.get("warn", []),
        panels=[parse_panel(p) for p in meta.get("panel", [])],
        prose=prose.strip(),
    )


def load_all(directory: Path | None = None) -> dict[str, Format]:
    """Every definition with a preamble, by name (README.md and common.md have none)."""
    paths = sorted((directory or FORMATS_DIR).glob("*.md"))
    return {p.stem: load(p) for p in paths if p.read_text().startswith("---\n")}
