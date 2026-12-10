import datetime as dt
import os

from pa import dates, hearing, screen
from pa.formats import load_all
from pa.store import Store


def test_page_starts_today(tmp_path, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 13, 30))  # a Monday
    s = Store(tmp_path / "data", load_all())
    s.init()
    s.file("agenda").add([
        "2026-10-08 Th 10:00 Hairdresser",
        "2026-10-10..2026-10-13 Sa-Tu Anna visiting",
        "2026-10-12 Mo 09:00-12:00 Dissertation",
        "2026-10-14 We Holiday",
    ])
    s.file("finance").add(["2026-10-02 -12.50 books Novel"])
    assert screen.page(s.file("agenda")).splitlines() == [
        "2026-10-10..2026-10-13 Sa-Tu Anna visiting",  # still running
        "2026-10-12 Mo 09:00-12:00 Dissertation",  # earlier today
        "2026-10-14 We Holiday",
    ]
    assert screen.page(s.file("finance")) == s.file("finance").view()  # the month, as it is, and nothing left out


def keyed(chat: screen.Screen, *keys: str) -> tuple[str, int]:
    for key in keys:
        chat.edit(key)
    return chat.line, chat.pos


def test_input_editing(tmp_path):
    chat = screen.Screen(Store(tmp_path, load_all()), [], 60)
    assert keyed(chat, *"hello word") == ("hello word", 10)
    assert keyed(chat, "\x1b[D", "\x1b[D", "\x7f") == ("hello wrd", 7)  # Left, Backspace
    assert keyed(chat, "\x1b[H", "\x1b[3~", "é") == ("éello wrd", 1)  # Home, Delete
    assert keyed(chat, "\x1b[F", "\x1b[C") == ("éello wrd", 9)  # End; Right stops there
    assert keyed(chat, "\x1b[A", "\x15", "\x1b[1;5D") == ("éello wrd", 9)  # keys it does not know change nothing
    assert keyed(chat, "\x1b") == ("", 0)  # Esc empties it


def test_keys():
    r, w = os.pipe()
    os.write(w, "a\x1b[Aé\x1b\x1bOH\x1b[3~".encode())
    got = screen.keys(r)
    assert [next(got) for _ in range(6)] == ["a", "\x1b[A", "é", "\x1b", "\x1bOH", "\x1b[3~"]
    os.write(w, b"\x1b")  # Esc on its own, in a read of its own
    assert next(got) == "\x1b"


def test_input_tab(tmp_path):
    chat = screen.Screen(Store(tmp_path, load_all()), [], 60)
    assert keyed(chat, "/", "a", "\t") == ("/agenda", 7)
    chat.line, chat.pos = "", 0
    assert keyed(chat, "/", "\t") == ("/", 1)  # more than one: nothing to add


def test_input_scrolls_sideways(tmp_path):
    chat = screen.Screen(Store(tmp_path, load_all()), [], 60)
    chat.taking = True
    size = os.terminal_size((10, 5))  # 7 cells for text after the marker, the last one free
    keyed(chat, *"abcdefghijkl")
    assert chat.input_row(size).endswith(f"{screen.TINTED_MARK} …hijkl\033[5;9H\033[?25h")  # the cursor after the end
    keyed(chat, "\x1b[H")
    assert chat.input_row(size).endswith(f"{screen.TINTED_MARK} abcdef…\033[5;3H\033[?25h")
    keyed(chat, "\x1b[F", "\x7f", "\x7f", "\x7f", "\x7f")
    assert chat.input_row(size).endswith(f"{screen.TINTED_MARK} …defgh\033[5;9H\033[?25h")  # shorter: shifts back, no gap
    chat.taking = False  # sent: grayed out, cut, no cursor
    chat.line = "x" * 20
    assert chat.input_row(size) == f"\033[?25l\033[5;1H{screen.PANEL_BG}\033[2K{screen.DIM}› xxxxxx…{screen.RESET}"


class FakeEars:
    """Stands in for hearing.Ears: hears `text`, or fails with `problem` at start or stop."""

    def __init__(self, text="Bought milk.", problem=None, at="stop"):
        self.text, self.problem, self.at, self.done = text, problem, at, []

    def start(self):
        self.done.append("start")
        if self.problem and self.at == "start":
            raise hearing.Unheard(self.problem)

    def stop(self):
        self.done.append("stop")
        if self.problem and self.at == "stop":
            raise hearing.Unheard(self.problem)
        return self.text

    def cancel(self):
        self.done.append("cancel")


def typed(tmp_path, ears, *keys):
    """What the input row sends after `keys`, and the chat."""
    chat = screen.Screen(Store(tmp_path, load_all()), [], 60, ears)
    chat.draw = lambda: None
    chat.write = lambda text: None
    chat.keys = iter(keys)
    return chat.read(), chat


def test_input_records(tmp_path):
    ears = FakeEars()
    assert typed(tmp_path, ears, "\r", "\r", "\r")[0] == "Bought milk."  # record, stop, send
    assert ears.done == ["start", "stop"]
    assert typed(tmp_path, FakeEars(), "\r", "\r", "\x7f", "\r")[0] == "Bought milk"  # corrected before sending


def test_input_record_cancelled_or_failed(tmp_path):
    ears = FakeEars()
    assert typed(tmp_path, ears, "\r", "x", "\x1b", "h", "i", "\r")[0] == "hi"  # Esc cancels; keys meanwhile do nothing
    assert ears.done == ["start", "cancel"]
    sent, chat = typed(tmp_path, FakeEars(problem="microphone not connected: x", at="start"), "\r", "o", "k", "\r")
    assert sent == "ok" and chat.lines == [("note", "microphone not connected: x")]
    sent, chat = typed(tmp_path, FakeEars(problem="nothing understood"), "\r", "\r", "o", "k", "\r")
    assert sent == "ok" and chat.lines == [("note", "nothing understood")]


def test_input_without_ears(tmp_path):
    assert typed(tmp_path, None, "\r")[0] == ""  # Enter on an empty line sends nothing, as before
