"""The chat: the dashboard with an input line under it; the conversation and the files in a pager.

Where each part of an answer shows depends on its status: `changed` nowhere (the dashboard shows
the change); `answer` and `note` in the rows above the input until the next message; `question`
there too, after them, until the next reply. A reply that asks nothing resolves the question; one that
starts a new conversation drops it, and says so. Problems show as notes. /chat opens the
conversation, as the one-off CLI prints it, in `less` (scroll, search, q back), at its end;
/agenda (any data file, by name) the file's default view from today on, highlighted. Tab completes
a command. /exit, Ctrl+C or Ctrl+D quits. Any other line starting with / is not a message: it is
never sent, a note lists the commands. With [asr] in config.toml, Enter on an empty line records
(pa/hearing.py): Enter again stops, Esc cancels; what was said lands in the input row, to be
corrected and sent with Enter.

The terminal: the alternate screen, the dashboard on top, a dark panel at the bottom: the answer
rows, then the input row. The answer rows are always kept, so the dashboard does not move when an
answer comes or goes. The input is one row that scrolls sideways (… where the text runs on), edited
here, key by key, the terminal echoing nothing: Left/Right, Home/End, Backspace/Delete, Tab, Esc
empties it. A message sent stays there, grayed out, until its answer is there; what is typed meanwhile shows then.
All of it is drawn under one lock: a thread redraws the screen when a data file changes, the minute
turns or the window is resized. While the pager is open nothing is drawn; after it the screen is set
up again.
"""

import codecs
import os
import re
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import tty
from collections.abc import Callable, Iterator

from pa import dash, dates, hearing, llm, palette
from pa.agent import Conversation, Turn
from pa.store import DataFile, Store

ANSI = dash.ANSI
DIM, RESET = palette.FAINT, palette.RESET
PANEL_BG = palette.PANEL
ANSWER_ROWS = 3  # the panel's rows above the input row
MARK = "›"  # before what the user typed: the input row and the transcript; one cell wide (the cursor counts on it)
TINTED_MARK = f"{palette.NORMAL}{MARK}{palette.DEFAULT_FG}"  # quieter than the text; foreground only, the panel stays
KEY = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1bO.|\x1b(?![\[O])|[^\x1b]", re.S)  # a character, an escape sequence or Esc
HOME, END = ("\x1b[H", "\x1bOH", "\x1b[1~"), ("\x1b[F", "\x1bOF", "\x1b[4~")  # as terminals send them

Handle = Callable[[str, Conversation | None, Callable[[str], None]], Turn]  # message, conversation, out -> turn


def page(f: DataFile) -> str:
    """A file's default view for the screen: a dated view that looks back (-7d..+30d) starts today.
    Without the note on what it leaves out, which is for the model."""
    return f.render(f.selected(re.sub(r"^(\w+(?: yearly)? in )(-\S*)?\.\.", r"\g<1>0d..", f.fmt.view)))


def keys(fd: int) -> Iterator[str]:
    """The keys pressed, one by one: a character, or an escape sequence whole (arrows, Home, Delete)."""
    decode = codecs.getincrementaldecoder("utf-8")(errors="replace").decode
    pending = ""
    while True:
        if not (data := os.read(fd, 1024)):
            raise EOFError  # the terminal is gone
        pending += decode(data)
        while m := KEY.match(pending):
            yield m.group()
            pending = pending[m.end():]


def colors() -> dict[str, str]:
    """An answer's colour by its status, here and in the transcript: a note as overdue (act), a
    question as running (you are in it); changed as what is done on the dashboard."""
    levels = dash.levels()
    return {"changed": levels["done"], "answer": palette.BRIGHT, "note": levels["overdue"], "question": levels["running"],
            "working": DIM}


class Screen:
    def __init__(self, store: Store, names: list[str], width: int, ears: hearing.Ears | None = None):
        self.store, self.names, self.width, self.ears = store, names, width, ears
        self.listening: str | None = None  # in place of the input row: recording, or the text being made of it
        self.question = ""  # the open question
        self.lines: list[tuple[str, str]] = []  # (status, text) above the input
        self.working: str | None = None  # what the model is doing, in place of the lines ("": nothing yet)
        self.paged = False  # the pager has the terminal
        self.transcript: list[str] = []
        self.line, self.pos, self.offset = "", 0, 0  # the input row: text, cursor, first character shown
        self.taking = False  # the input row takes keys; else it shows the message sent, grayed out
        self.lock = threading.RLock()

    def note(self, text: str) -> None:
        self.lines.append(("note", text))
        self.draw()

    def commands(self) -> list[str]:
        return ["/chat", *(f"/{name}" for name in self.store.formats), "/exit"]

    def run(self, handle: Handle) -> None:
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        tty.setcbreak(fd)  # keys as they are pressed, not echoed; Ctrl+C still interrupts
        self.keys = keys(fd)
        self.write("\033[?1049h\033[2J")
        threading.Thread(target=self.watch, daemon=True).start()
        conv = None
        try:
            while True:
                text = self.read().strip()
                if text == "/exit":
                    break
                if text == "/chat":
                    self.page("\n".join(self.transcript), "Conversation", end=True)
                elif text[1:] in self.store.formats:
                    f = self.store.file(text[1:])
                    self.page("\n".join(dash.highlight(f.fmt, line) for line in page(f).splitlines()), f.fmt.file)
                elif text.startswith("/"):
                    self.lines = [("note", f"Unknown: {text} ({', '.join(self.commands())})")]
                elif text:
                    conv = self.answer(handle, text, conv)
        except (KeyboardInterrupt, EOFError):  # Ctrl+C, Ctrl+D
            pass
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
            self.write(RESET + "\033[?25h\033[?1049l")

    def read(self) -> str:
        """A line typed in the input row. Enter sends it: it stays there, grayed out, until the next."""
        with self.lock:
            self.line, self.pos, self.offset, self.taking = "", 0, 0, True
        self.draw()
        while (key := next(self.keys)) not in ("\r", "\n") or (not self.line and self.ears):
            if key in ("\r", "\n"):
                self.listen()
                continue
            with self.lock:
                self.edit(key)
                self.write(self.input_row(shutil.get_terminal_size()))
        with self.lock:
            self.taking = False
            self.write(self.input_row(shutil.get_terminal_size()))
        return self.line

    def listen(self) -> None:
        """Record until Enter (Esc cancels); what was said goes into the input row."""
        try:
            self.ears.start()
        except hearing.Unheard as e:
            self.note(str(e))
            return
        self.show_listening("● Recording · Enter stops, Esc cancels")
        while (key := next(self.keys)) not in ("\r", "\n", "\x1b"):
            pass
        text = ""
        if key == "\x1b":
            self.ears.cancel()
        else:
            self.show_listening("… transcribing")
            try:
                text = self.ears.stop()
            except hearing.Unheard as e:
                self.lines.append(("note", str(e)))
        with self.lock:
            self.listening, self.line, self.pos = None, text, len(text)
        self.draw()

    def show_listening(self, text: str) -> None:
        with self.lock:
            self.listening = text
            self.write(self.input_row(shutil.get_terminal_size()))

    def edit(self, key: str) -> None:
        """One key's change to the input line."""
        line, pos = self.line, self.pos
        if key == "\x1b[D":  # Left
            pos = max(pos - 1, 0)
        elif key == "\x1b[C":  # Right
            pos = min(pos + 1, len(line))
        elif key in HOME:
            pos = 0
        elif key in END:
            pos = len(line)
        elif key in ("\x7f", "\x08"):  # Backspace
            line, pos = line[:max(pos - 1, 0)] + line[pos:], max(pos - 1, 0)
        elif key == "\x1b[3~":  # Delete
            line = line[:pos] + line[pos + 1:]
        elif key == "\x1b":  # Esc
            line, pos = "", 0
        elif key == "\x04" and not line:  # Ctrl+D on an empty line quits
            raise EOFError
        elif key == "\t":  # a command, as far as it is the only one
            found = [c for c in self.commands() if c.startswith(line)] if pos == len(line) else []
            if found:
                line = os.path.commonprefix(found)
                pos = len(line)
        elif key.isprintable():
            line, pos = line[:pos] + key + line[pos:], pos + 1
        self.line, self.pos = line, pos

    def input_row(self, size: os.terminal_size) -> str:
        """The input row: the line being typed, scrolled sideways to keep the cursor in view (…
        where it runs on), the cursor in it; or the message sent, grayed out, the cursor hidden.
        The row's last cell stays free, so the terminal never wraps."""
        room = size.columns - 3
        row = f"\033[{size.lines};1H{PANEL_BG}\033[2K"
        if self.listening:
            return f"\033[?25l{row}{colors()['question']}{MARK} {self.listening[:room]}{RESET}"
        if not self.taking:
            sent = self.line if len(self.line) <= room else self.line[:room - 1] + "…"
            return f"\033[?25l{row}{DIM}{MARK} {sent}{RESET}"
        offset = max(min(self.offset, len(self.line) - room + 1), 0)  # no room left empty while text is hidden
        self.offset = offset = min(max(offset, self.pos - room + 1), max(self.pos - 1, 0))  # the cursor in view
        shown = self.line[offset:offset + room]
        if offset:
            shown = "…" + shown[1:]
        if len(self.line) > offset + room:
            shown = shown[:-1] + "…"
        return f"{row}{TINTED_MARK} {shown}\033[{size.lines};{3 + self.pos - offset}H\033[?25h"

    def answer(self, handle: Handle, text: str, conv: Conversation | None) -> Conversation:
        asked, self.lines, self.working = self.question, [], ""
        self.transcript += ["", f"{TINTED_MARK} {text}"]

        def out(line: str) -> None:
            self.transcript.append(line)
            self.working = ANSI.sub("", line).strip()
            self.draw()

        try:
            turn = handle(text, conv, out)
        except llm.Unreachable as e:  # the chat stays; the message can be sent again once it runs
            self.working = None
            self.lines.append(("note", str(e)))
            return conv
        self.working = None
        self.question = " ".join(text for status, text in turn.parts if status == "question")
        if asked and turn.conversation is not conv:
            self.lines.append(("note", f"Dropped: {asked}"))
        self.lines += [(status, text) for status, text in turn.parts if status in ("answer", "note")]
        return turn.conversation

    def page(self, text: str, title: str, end: bool = False) -> None:
        """`text` in less, from its start or its end; the screen is set up again afterwards."""
        with self.lock:  # a draw already under way finishes first, none starts after
            self.paged = True
        sys.stdout.write(RESET + "\033[?25h\033[2J")
        sys.stdout.flush()
        prompt = re.sub(r"([?:.\\%])", r"\\\1", f"{title}  q back")
        quiet = signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C in less is less's, not the chat's
        try:
            subprocess.run(["less", "-R", "-X", "-P" + prompt, *(["+G"] if end else [])], input=text.encode(),
                           preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        finally:
            signal.signal(signal.SIGINT, quiet)
        self.paged = False
        self.write("\033[2J")

    def watch(self) -> None:
        shown = None
        while True:
            state = [p.stat().st_mtime_ns for p in sorted(self.store.root.glob("*.txt"))], dates.now(), shutil.get_terminal_size()
            if state != shown:
                shown = state
                self.draw()
            time.sleep(1)

    def answers(self, width: int) -> list[str]:
        """The answer rows, from the top: what the model is doing, or the answers, then the open
        question (always whole). What does not fit is cut, marked …; /chat has it all."""
        if self.working is not None:
            rows = [("working", f"… {self.working}"[:width - 2])]
        else:
            fit = lambda status, text: [(status, part) for part in dash.wrap(text, width - 2, width - 2)]
            question = fit("question", self.question)[-ANSWER_ROWS:] if self.question else []
            rows = [row for status, text in self.lines for row in fit(status, text)]
            room = ANSWER_ROWS - len(question)
            if len(rows) > room:
                rows = rows[:room]
                if rows:
                    rows[-1] = (rows[-1][0], rows[-1][1][:width - 4] + " …")
            rows += question
        rows += [("answer", "")] * (ANSWER_ROWS - len(rows))
        return [f"{PANEL_BG}\033[2K{colors()[status]} {text}{RESET}" for status, text in rows]

    def draw(self) -> None:
        """Every row: the dashboard, a blank row, the answer rows, the input row."""
        if self.paged:
            return
        size = shutil.get_terminal_size()
        width, rows = min(size.columns, self.width), size.lines
        low = self.answers(width)
        room = max(rows - 1 - ANSWER_ROWS - 1, 0)
        high = dash.text(dash.build(self.store, self.names), width, True).splitlines()[:room]
        screen = (high + [""] * (rows - 1 - len(high) - len(low)) + low)[-(rows - 1):] if rows > 1 else []
        with self.lock:  # the input row as it is now
            self.write("\033[?25l" + RESET + "".join(f"\033[{i};1H\033[2K{line}" for i, line in enumerate(screen, 1))
                       + self.input_row(size))

    def write(self, text: str) -> None:
        """Nothing while the pager has the terminal."""
        with self.lock:
            if not self.paged:
                sys.stdout.write(text)
                sys.stdout.flush()
