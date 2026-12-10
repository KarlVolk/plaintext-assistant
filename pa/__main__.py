"""CLI. Settings come from config.toml.

    uv run python -m pa                         chat: the dashboard, an input line under it (/exit, Ctrl+C or Ctrl+D quits)
    uv run python -m pa dash                    the dashboard, kept up to date (Ctrl+C quits)
    uv run python -m pa "Bought milk"           one message, in a fresh conversation
    uv run python -m pa init                    create config.toml (from config.example.toml) and the data repo
    uv run python -m pa init --demo             the same, the data files filled from examples/, dated to this week
    uv run python -m pa cmd "view agenda"       run commands by hand ("cmd -" reads stdin)

In the chat (pa/screen.py), the conversation stays open across messages; the model starts a fresh
one when a message is unrelated or the context is full. Every message (or command script) that edits files
is one git commit in the data repo. Before each message, agenda.txt is filled from
recurring.txt (its own commit). With an [asr] section (a transcription server, started separately), Enter on
an empty input line records what is said into the input line. Every conversation is logged in full (all messages sent and
received, routing included) to the logs dir of config.toml, one file per conversation.
"""

import datetime as dt
import re
import shutil
import sys
import termios
import time
from collections.abc import Callable
from pathlib import Path

from pa import config, dash, dates, formats, hearing, llm, palette, recur, screen

try:  # in development: not part of every copy of the project
    from pa import speech
except ImportError:
    speech = None
try:
    from pa import weather
except ImportError:
    weather = None
from pa.agent import Conversation, Turn, respond
from pa.commands import run
from pa.formats import load_all
from pa.store import Store


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["init"] and config.create():
        print(f"{config.PATH} created from {config.EXAMPLE.name}: check the data dir and the LLM endpoint")
    cfg = config.load()
    formats.FORMATS_DIR = cfg.formats
    if weather:
        weather.use(cfg)
    palette.use(cfg.colors.active, cfg.colors.attention)
    store = Store(cfg.data, load_all())
    if args in (["init"], ["init", "--demo"]):
        if args[1:] and any(p.stat().st_size for p in cfg.data.glob("*.txt")):
            print(f"{cfg.data} already holds data: the examples go only into empty files", file=sys.stderr)
            return 1
        if args[1:]:
            demo(cfg.data)
        store.init()
        print(f"data repo ready: {cfg.data}")
    elif args == ["dash"]:
        fill(store)
        watch(store, cfg)
    elif args[:1] == ["cmd"]:
        fill(store)
        script = sys.stdin.read() if args[1:] == ["-"] else " ".join(args[1:])
        transcript, edited = run(store, script)
        print(transcript)
        if edited:
            store.commit(script.strip().splitlines()[0][:72])
    elif args:
        try:
            handle(store, cfg, " ".join(args))
        except llm.Unreachable as e:
            print(e, file=sys.stderr)
            return 1
    else:
        ears = hearing.Ears(cfg.asr) if cfg.asr else None
        chat = screen.Screen(store, cfg.dashboard, DASH_WIDTH, ears)
        voice = speech.start(cfg, chat.note) if speech else None
        try:
            chat.run(lambda text, conv, out: handle(store, cfg, text, conv, voice.say if voice else None, out))
        finally:
            if voice:
                voice.close()
            if ears:
                ears.close()
    return 0


DIM, RESET = palette.FAINT, palette.RESET
CLEAR = "\033[H\033[2J"  # cursor home, clear the screen
SCREEN_ON, SCREEN_OFF = "\033[?1049h\033[?25l", "\033[?25h\033[?1049l"  # alternate screen and hidden cursor, and back
DASH_WIDTH = 60  # columns at most; a phone held upright has about 36


def handle(store: Store, cfg: config.Config, text: str, conv: Conversation | None = None,
           say: Callable[[str], None] | None = None, out: Callable[[str], None] = print) -> Turn:
    """Answer one message and put out, for inspection: the files and each command as they happen,
    then what changed and the answer (and to `say`, if given). The full exchange is in
    the log. The turn's conversation is the one the next message continues."""
    fill(store, out)
    start = time.monotonic()
    turn = respond(store, cfg.llm, text, conv, show=lambda line: out(f"{DIM}{line[:100]}{'…' if len(line) > 100 else ''}{RESET}"))
    log(cfg, turn.conversation)
    out(f"{DIM}{turn.calls} calls · {turn.tokens} tokens · {turn.errors} errors · {time.monotonic() - start:.1f} s{RESET}")
    for line in changes(store):
        color = palette.REMOVED if line.startswith("  -") else palette.ADDED if line.startswith("  +") else DIM
        out(color + line + RESET)
    for status, text in turn.parts:
        out(f"{screen.colors()[status]}{status}:{RESET} {text}")
    if say:
        say(turn.answer)
    if turn.edited:
        store.commit(text[:72])
    return turn


def watch(store: Store, cfg: config.Config) -> None:
    """The dashboard, redrawn whenever a data file changes, the minute turns (panels run from
    now) or the window is resized; for a pane beside the chat. Printed once when piped.
    Live, it takes the alternate screen with the cursor hidden and keys not echoed, and gives
    the terminal back as it was on Ctrl+C."""
    draw = lambda width, color: dash.text(dash.build(store, cfg.dashboard), min(width, DASH_WIDTH), color)
    if not sys.stdout.isatty():
        print(draw(DASH_WIDTH, False))
        return
    saved = termios.tcgetattr(sys.stdin) if sys.stdin.isatty() else None
    if saved:
        quiet = termios.tcgetattr(sys.stdin)
        quiet[3] &= ~(termios.ECHO | termios.ICANON)  # lflags: no echo, no line editing
        termios.tcsetattr(sys.stdin, termios.TCSANOW, quiet)
    print(SCREEN_ON, end="")
    shown = None
    try:
        while True:
            size = shutil.get_terminal_size()
            state = [p.stat().st_mtime_ns for p in sorted(store.root.glob("*.txt"))], dates.now(), size
            if state != shown:
                shown = state
                print(CLEAR + draw(size.columns, True), end="", flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        print(SCREEN_OFF, end="", flush=True)
        if saved:
            termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, saved)  # also drops the keys typed meanwhile


EXAMPLES = config.ROOT / "examples"
EXAMPLES_WEEK = dt.date(2026, 10, 5)  # the Monday of the week the examples were written for


def demo(data: Path) -> None:
    """Fill the data dir from the examples, every date moved by whole weeks into this one, so the
    weekdays still match their dates."""
    shift = dt.timedelta(weeks=(dates.today() - EXAMPLES_WEEK).days // 7)
    move = lambda m: (dt.date.fromisoformat(m[0]) + shift).isoformat()
    data.mkdir(parents=True, exist_ok=True)
    for path in sorted(EXAMPLES.glob("*.txt")):
        (data / path.name).write_text(re.sub(r"\d{4}-\d{2}-\d{2}", move, path.read_text()))


def fill(store: Store, out: Callable[[str], None] = print) -> None:
    """Write the recurring events due by now into the agenda, committed on their own."""
    if filled := recur.sync(store):
        for line in filled:
            out(f"{DIM}recurring: {line}{RESET}")
        store.commit("recurring: agenda filled")


def changes(store: Store) -> list[str]:
    """The uncommitted edits, compact: each file's name, then its removed and added lines."""
    out = []
    for line in store.git("diff", "-U0", "--no-color", "--", "*.txt").stdout.splitlines():
        if line.startswith("+++ b/"):
            out.append(line.removeprefix("+++ b/"))
        elif line[:1] in ("+", "-") and not line.startswith(("+++", "---")):
            out.append(f"  {line[0]} {line[1:]}")
    return out


def log(cfg: config.Config, conv: Conversation) -> None:
    """Write the whole conversation so far (rewritten after every message): each routing call,
    then the conversation as the model saw it."""
    cfg.logs.mkdir(exist_ok=True)
    path = cfg.logs / f"{conv.started:%Y%m%d-%H%M%S}.txt"
    head = [f"conversation started {conv.started:%Y-%m-%d %H:%M:%S}", f"model: {cfg.llm.model}  files: {' '.join(conv.files)}"]
    parts = [(f"routing {i} {m['role']}", m["content"]) for i, call in enumerate(conv.routing, 1) for m in call]
    parts += [(m["role"], "\n".join(filter(None, [m["content"], *(f"→ {c['function']['name']} {c['function']['arguments']}"
                                                                  for c in m.get("tool_calls", []))])))
              for m in conv.messages]
    path.write_text("\n".join(head) + "".join(f"\n\n======== {label} ========\n{content}" for label, content in parts) + "\n")


if __name__ == "__main__":
    sys.exit(main())
