"""Prompt text: file routing, and the system prompt for the command loop."""

import datetime as dt

from pa import dates, formats

try:  # optional: not part of every copy of the project
    from pa import weather
except ImportError:
    weather = None
from pa.formats import Format
from pa.store import RECENT_DAYS, Store

ROUTE = """You manage the user's structured plain text files. Here you only pick the files for the
user's new message; the next step reads and changes them. Decide true or false:
{continues}- each file: true if the message might change it, or if it might hold information the message needs.

{menu}"""
ROUTE_CONTINUES = """- continues: true if it continues the conversation so far (answers a question, follows up on it,
  corrects something); false if it is a request of its own.
"""
STATUS = """- changed: a change you made, confirmed in a few words.
- answer: the information asked for.
- note: anything important the user must know: an overlap, a skipped entry, an assumption you made,
  what you could not do.
- question: something is unclear, ambiguous or missing. Ask just one short question; the answer comes as the user's next message.
The text is read aloud: plain spoken sentences, no Markdown, lists, emoji or symbols. Do not repeat
the request."""

COMMANDS = """You manage the user's structured plain text files. You read and change them only with commands.

## Commands

Write commands in a ```sh block, one per line. You get their output back, then continue.
When the request is done, answer the user with reply, in a block of its own, in {language}: one line
`reply STATUS TEXT` per part of your answer, for example `reply changed Moved the hairdresser to Thursday, four pm.`
STATUS is one of:
""" + STATUS + """

    view FILE [all]          the file's default view; `all` for the whole file
    range FILE FROM TO       entries between two dates (YYYY-MM-DD, today, -7d, +2w)
    grep FILE PATTERN        entries matching a regex; FILE * searches all files
    add FILE LINE            add a line; several: add FILE <<EOF, the lines, EOF
    replace FILE OLD "NEW"   replace one line
    delete FILE OLD          delete one line (a note's header line deletes the note)
    date EXPR [EXPR]         a date's weekday and distance from today, or the days between two dates
    reply STATUS TEXT        one part of your answer to the user; replies end the request

OLD is the complete current line, copied exactly, in double quotes.
Never work out dates yourself: run date for a date counted from today ("in 6 weeks": date +6w),
the weekday of a date not in the calendar, and every number of days (how long ago, how long until).
Files keep their own sort order; just add. Every edit is checked: on an error, fix the line and retry.
Views show only part of a file: range or view all show more of it. For relevant context on anything
the request concerns (a person, a place, a topic), grep * NAME shows what all files hold on it."""

TOOLS = """You manage the user's structured plain text files. You read and change them only with the tools.

## Tools

Call tools to read and change files. You get their results back, then continue.
When the request is done, answer the user with reply, as the only call, in {language}: one part per
part of your answer, each a status and its text,
for example status changed, text "Moved the hairdresser to Thursday, four pm." The status is one of:
""" + STATUS + """

old is the complete current line, copied exactly.
Never work out dates yourself: call date for a date counted from today ("in 6 weeks": date +6w),
the weekday of a date not in the calendar, and every number of days (how long ago, how long until).
Files keep their own sort order; just add. Every edit is checked: on an error, fix the line and retry.
Views show only part of a file: range or view with all show more of it. For relevant context on anything
the request concerns (a person, a place, a topic), grep with file * shows what all files hold on it."""


def menu(store: Store, peek: int) -> str:
    """Per file: '- agenda: appointments' (from the definition's title), then `peek` lines
    of its default view, so routing sees what is actually in there."""
    out = []
    for name, fmt in store.formats.items():
        out.append(f"- {name}: {fmt.prose.splitlines()[0].split('— ', 1)[-1]}")
        out += [f"    {l}" for l in store.file(name).peek(peek)]
    return "\n".join(out)


def calendar(back: int = 7, ahead: int = 21) -> str:
    """Three to four weeks of weekday + date, so the model looks dates up instead of computing them."""
    today = dates.today()
    days = [today + dt.timedelta(days=d) for d in range(-back, ahead + 1)]
    lines, week = [], []
    for day in days:
        week.append(f"{dates.WD[day.weekday()]} {day}" + (" (today)" if day == today else ""))
        if day.weekday() == 6 or day == days[-1]:
            lines.append(", ".join(week))
            week = []
    return "\n".join(lines)


def preferences(store: Store, names: list[str]) -> list[str]:
    """The standing rules that concern these files, plus the `[*]` ones."""
    rules = []
    for line in store.file("preferences").lines():
        scope, _, rule = line.partition("] ")
        targets = scope.lstrip("[").split(",")
        if rule and ("*" in targets or set(targets) & set(names)):
            rules.append(rule)
    return rules


def definitions(store: Store, names: list[str], loaded: list[str]) -> list[str]:
    """Each file's prose with its words in use, then the standing rules for these files that
    the already loaded ones did not bring in."""
    parts = []
    for n in names:
        words = store.file(n).vocabulary()
        parts.append(store.formats[n].prose + (f"\n\nWords in use (last {RECENT_DAYS} days, most used first): {words}" if words else ""))
    known = preferences(store, loaded) if loaded else []  # [*] rules came with the first files
    if rules := [r for r in preferences(store, names) if r not in known]:
        parts.append("# The user's standing rules\n\n" + "\n".join(f"- {r}" for r in rules))
    return parts


def now() -> str:
    t = dates.now()
    return f"Today is {dates.WEEKDAYS[t.weekday()]}, {t:%Y-%m-%d}, and it is now {t:%H:%M} ({dates.daypart(t)})."


def files(store: Store) -> str:
    """Every file, so the model can use one routing did not pick: its definition comes with
    the output of the first command on it (see commands.run)."""
    return f"# Files\n\n{menu(store, peek=0)}"


def system(store: Store, names: list[str], language: str, tools: bool = False) -> str:
    """The system prompt: the commands (as ```sh blocks, or as tools), the files, the shared rules,
    the calendar, then the routed files' definitions. What changes least comes first, so the server
    reuses it from its prompt cache: the routed files' part last (before it, ~1,300 tokens were
    reused per new conversation, after it ~2,000)."""
    head = (TOOLS if tools else COMMANDS).format(language=language)
    routed = (f"# Definitions\n\nThe definitions of {', '.join(names) or 'none of the files'} follow. "
              "Any other file's definition comes with the output of your first command on it.")
    parts = [head, files(store), (formats.FORMATS_DIR / "common.md").read_text().strip(), f"# Calendar\n\n{calendar()}",
             routed, *definitions(store, names, [])]
    return "\n\n".join(parts)


def routed(exchanges: list[tuple[str, str]], text: str) -> str:
    """The routing call's user message: the conversation so far (last exchanges, answers cut
    short), then the new message."""
    if not exchanges:
        return text
    lines = [f"User: {m}\nAssistant: {a[:300]}" for m, a in exchanges[-3:]]
    return "Conversation so far:\n" + "\n".join(lines) + f"\n\nNew message: {text}"


def follow_up(store: Store, added: list[str], loaded: list[str], text: str, language: str) -> str:
    """A further message in an open conversation: what the files new to the conversation bring
    (definition, words, rules, view), then the request."""
    return "\n\n".join([*definitions(store, added, loaded), request(store, added, text, language)])


def forecast(names: list[str]) -> str:
    """The weather, if the agenda is among the files: routed, or loaded on demand by a command."""
    return weather.section() if weather and "agenda" in names else ""


def request(store: Store, names: list[str], text: str, language: str) -> str:
    """The user's request, preceded by the default view of each file and the time, and followed
    by the reply language. Both sit right by the request: at the top of the message or in the
    system prompt, the model overlooked the time (suggested a run "this morning" at 22:11) and
    replied in the request's language instead of the one asked for."""
    views = [f"$ view {n}\n{store.file(n).view()}" for n in names]
    outlook = forecast(names)
    return (("Current files:\n```\n" + "\n\n".join(views) + "\n```\n\n" if views else "")
            + (outlook + "\n\n" if outlook else "")
            + f"{now()}\nRequest: {text}\n(Reply in {language}.)")
