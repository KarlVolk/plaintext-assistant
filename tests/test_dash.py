import datetime as dt

import pytest

from pa import dash, dates, palette
from pa.formats import Panel, load_all, parse_panel
from pa.store import Store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 13, 30))  # a Monday
    s = Store(tmp_path / "data", load_all())
    s.init()
    s.file("agenda").add([
        "2026-10-10..2026-10-13 Sa-Tu Anna visiting",
        "2026-10-12 Mo 09:00-12:00 Thesis",
        "2026-10-12 Mo 13:00-14:00 Call with Jack",
        "2026-10-12 Mo 15:00 Dentist where:MainSt.12",
        "2026-10-13 Tu 10:30 Meeting where:Campus",
        "2026-10-14 We Holiday",
    ])
    s.file("todo").add([
        "2026-10-01 Fix bike light @home",
        "(A) 2026-10-05 Send tax return +taxes due:2026-10-16",
        "2026-10-06 Mail the professor due:2026-10-11",
        "x 2026-10-09 2026-10-01 Call Jack",
    ])
    s.file("contacts").add(["Lisa Klein: bday:1990-10-16", "Max: bday:--12-24", "Tom: bday:--10-12"])
    return s


def test_parse_panel():
    assert parse_panel("Tasks: no done, by prio due, top 5, show prio text due, ticked done in today") == \
        Panel("Tasks", "no done", ["prio", "due"], 5, ["prio", "text", "due"], "done in today")


def test_dashboard(store):
    assert dash.text(dash.build(store, ["agenda", "todo", "contacts"]), 44) == """\
APPOINTMENTS
 Today
               Anna visiting
  13:00-14:00  Call with Jack
  15:00        Dentist  MainSt.12  in 1:30 h
 Tomorrow
  10:30        Meeting     Campus

TASKS
  - (A)  Send tax return                  Fr
  -      Mail the professor        yesterday
  -      Fix bike light

BIRTHDAYS
  Tom                                  today
  Lisa Klein                              Fr"""


def test_levels(store):
    appointments, tasks, birthdays = dash.build(store, ["agenda", "todo", "contacts"])
    assert [r.level for g in appointments.groups for r in g.rows] == ["normal", "running", "today", "later"]  # running, next
    assert [r.level for g in tasks.groups for r in g.rows] == ["normal", "overdue", "normal"]  # overdue
    assert [r.level for g in birthdays.groups for r in g.rows] == ["today", "normal"]


def test_countdown(store, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 14, 5))
    appointments = dash.build(store, ["agenda"])[0]
    assert [r.cells[-1] for r in appointments.groups[0].rows] == [("until", ""), ("until", "in 55 min")]
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 16, 0))
    assert all(len(r.cells) == 3 for g in dash.build(store, ["agenda"])[0].groups for r in g.rows)  # none left today


def test_open_end_runs_until_the_next(store, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 16, 0))
    levels = lambda: [(r.cells[1][1], r.level) for g in dash.build(store, ["agenda"])[0].groups for r in g.rows]
    assert levels()[:2] == [("Anna visiting", "normal"), ("Dentist", "running")]  # began at 15:00, nothing since
    store.file("agenda").add(["2026-10-12 Mo 17:00 Cooking"])
    assert levels()[1:3] == [("Dentist", "running"), ("Cooking", "today")]
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 17, 0))
    assert levels()[1:2] == [("Cooking", "running")]  # Dentist is over


def test_implied_end(store):
    store.file("agenda").add(["2026-10-12 Mo 17:00 Cooking"])
    assert dash.text(dash.build(store, ["agenda"]), 44).splitlines()[4:7] == [
        "  15:00-17:00  Dentist  MainSt.12  in 1:30 h",  # until Cooking starts
        "  17:00        Cooking",  # the day's last: open
        " Tomorrow",
    ]
    colored = dash.text(dash.build(store, ["agenda"]), 44, color=True).splitlines()
    assert colored[1] == dash.levels()["normal"] + " Today" + dash.RESET  # today's heading: as bright as its rows
    assert colored[6] == dash.HEADING + " Tomorrow" + dash.RESET
    colored = colored[4]
    assert colored.startswith(dash.levels()["today"] + "  15:00\033[2m-17:00\033[0m" + dash.levels()["today"] + "  Dentist")


def test_ticked(store, monkeypatch):
    store.file("todo").add(["x 2026-10-12 2026-10-02 Pick up parcel due:2026-10-12"])
    assert dash.text(dash.build(store, ["todo"]), 44).splitlines()[-2:] == [
        "  -      Fix bike light",
        "  ✓      Pick up parcel",
    ]
    colored = dash.text(dash.build(store, ["todo"]), 44, color=True).splitlines()[-1]
    assert colored.endswith("  ✓      \033[9mPick up parcel\033[0m")  # struck from the text on
    for line in ["(A) 2026-10-05 Send tax return +taxes due:2026-10-16",
                 "2026-10-06 Mail the professor due:2026-10-11", "2026-10-01 Fix bike light @home"]:
        store.file("todo").delete(line)
    assert [r.mark for g in dash.build(store, ["todo"])[0].groups for r in g.rows] == ["✓"]  # all done: still shown
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 13, 8, 0))
    assert dash.build(store, ["todo"]) == []  # yesterday's are gone


def test_empty_panels_are_left_out(store, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 11, 1, 10, 0))
    assert [b.title for b in dash.build(store, ["agenda", "todo", "contacts"])] == ["Tasks"]


def test_selection(store):
    agenda, todo, contacts = store.file("agenda"), store.file("todo"), store.file("contacts")
    assert [l[0] for l, _ in agenda.selected("span in now..now")][1:] == ["2026-10-12 Mo 13:00-14:00 Call with Jack",
                                                                          "2026-10-12 Mo 15:00 Dentist where:MainSt.12"]
    assert [f["text"] for _, f in todo.selected("due in ..+3d")] == ["Mail the professor due:2026-10-11"]
    assert len(todo.selected("has prio")) == 1
    assert [f["bday"] for _, f in contacts.selected("bday yearly in 0d..+90d")] == ["2026-10-16", "2026-12-24", "2026-10-12"]


def test_wrapping(store):
    store.file("todo").add(["2026-10-07 Get the papers for the conference in Hamburg ready due:2026-10-14"])
    assert dash.text(dash.build(store, ["todo"]), 36).splitlines()[1:] == [
        "  - (A)  Send tax return          Fr",
        "  -      Mail the          yesterday",
        "         professor",
        "  -      Get the papers           We",
        "         for the conference in",
        "         Hamburg ready",
        "  -      Fix bike light",
    ]
    assert dash.wrap("a Supercalifragilistic here", 10, 20) == ["a", "Supercalifragilistic", "here"]


def test_highlight_by_type():
    fmts = load_all()
    line = "2026-10-01 +2850.00 salary October +bonus"
    out = dash.highlight(fmts["finance"], line)
    assert dash.ANSI.sub("", out) == line
    assert f"{dash.HUES['amount']}+2850.00" in out  # an amount, not a +project tag
    assert f"{dash.HUES['tag']}+bonus" in out
    body = dash.highlight(fmts["notes"], "Key with Anna #household")  # a body line: only its tags
    assert body == f"Key with Anna {dash.HUES['tag']}#household{dash.RESET}"


def test_colors_from_config(monkeypatch):
    monkeypatch.setattr(palette, "ACTIVE", palette.ACTIVE)  # restored after the test
    monkeypatch.setattr(palette, "ATTENTION", palette.ATTENTION)
    palette.use("#FF0000", None)
    assert dash.levels()["running"] == palette.BOLD + "\033[38;2;255;0;0m"
    assert dash.levels()["overdue"] == palette.BOLD + "\033[38;2;255;160;102m"  # not given: stays
    with pytest.raises(ValueError):
        palette.use("red", None)
