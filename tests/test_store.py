import datetime as dt

import pytest

from pa import dates
from pa.commands import run
from pa.formats import load_all
from pa.store import Rejected, Store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 9, 10, 0))
    s = Store(tmp_path / "data", load_all())
    s.init()
    return s


def test_add_sorts_and_checks_weekday(store):
    f = store.file("agenda")
    f.add(["2026-10-14 We Hairdresser", "2026-10-07 We 14:30-16:00 Meeting with Jack", "2026-10-07 We Holiday"])
    assert f.lines() == ["2026-10-07 We Holiday", "2026-10-07 We 14:30-16:00 Meeting with Jack", "2026-10-14 We Hairdresser"]
    with pytest.raises(Rejected, match="wd must be Fr"):
        f.add(["2026-10-09 Th Cinema"])


def test_default_views(store):
    store.file("agenda").add(["2026-09-01 Tu old", "2026-10-20..2026-10-24 Tu-Sa Vacation"])
    assert store.file("agenda").view() == ("2026-10-20..2026-10-24 Tu-Sa Vacation\n\n(1 of 2 entries: dated 2026-10-02"
                                           " to 2026-11-08; range, grep or view agenda all show the rest)")
    store.file("todo").add(["2026-10-08 Buy milk +shopping", "x 2026-10-09 2026-10-01 Call Jack"])
    assert store.file("todo").view().splitlines()[0::2] == ["2026-10-08 Buy milk +shopping",
                                                             "(1 of 2 entries: those without done; range, grep or view todo all show the rest)"]
    store.file("finance").add(["2026-10-01 +100.00 salary x", "2026-10-02 -12.50 food y"])
    assert store.file("finance").view().endswith("amount by category: food -12.50, salary +100.00; total +87.50")  # nothing left out
    assert store.file("contacts").view() == "(no entries)"


def test_peek_starts_at_today(store):
    store.file("agenda").add(["2026-10-05 Mo a", "2026-10-07..2026-10-10 We-Sa b", "2026-10-12 Mo c", "2026-10-13 Tu d"])
    assert store.file("agenda").peek(2) == ["2026-10-07..2026-10-10 We-Sa b", "2026-10-12 Mo c"]  # b is not over yet
    assert store.file("agenda").peek(9) == ["2026-10-05 Mo a", "2026-10-07..2026-10-10 We-Sa b", "2026-10-12 Mo c", "2026-10-13 Tu d"]
    store.file("finance").add(["2026-10-06 -5.00 food a", "2026-10-07 -6.00 food b", "2026-10-08 -7.00 food c"])
    assert store.file("finance").peek(2) == ["2026-10-07 -6.00 food b", "2026-10-08 -7.00 food c"]  # nothing ahead: the newest


def test_replace_and_delete_by_text(store):
    f = store.file("todo")
    f.add(["(A) 2026-10-08 Buy milk"])
    f.replace("(A) 2026-10-08 Buy milk", "x 2026-10-09 2026-10-08 Buy milk")
    assert f.lines() == ["x 2026-10-09 2026-10-08 Buy milk"]
    with pytest.raises(Rejected, match="closest: x 2026-10-09"):
        f.delete("x 2026-10-09 2026-10-08 Buy")
    f.delete("x 2026-10-09 2026-10-08 Buy milk")
    assert f.lines() == []
    with pytest.raises(Rejected, match="done 2026-10-08 is before created 2026-10-09"):
        f.add(["x 2026-10-08 2026-10-09 Buy milk"])  # the two dates swapped


def test_records(store):
    f = store.file("notes")
    f.add(["## 2026-10-07 Jack #work", "Proposal by Friday."])
    f.add(["## 2026-10-08 Book tip", "Magic Mountain"])
    assert f.view() == ("## 2026-10-07 Jack #work\n\n## 2026-10-08 Book tip\n\n(headers only; the lines under them"
                        " are left out: grep notes WORD or view notes all shows them)")
    assert f.grep("magic") == "## 2026-10-08 Book tip\nMagic Mountain"
    assert f.grep(r"Magic\|Jack") == f.grep("Magic|Jack") != "(no entries)"  # bash alternation
    f.delete("## 2026-10-07 Jack #work")
    assert f.lines() == ["## 2026-10-08 Book tip", "Magic Mountain"]


def test_unique_and_known(store):
    store.file("contacts").add(["Anna Berg: sister"])
    with pytest.raises(Rejected, match="already exists"):
        store.file("contacts").add(["anna berg: tel:123"])
    store.file("finance").add(["2026-10-05 -5.00 food a"])
    assert store.file("finance").add(["2026-10-06 -5.00 fod b"]) == ["new category 'fod'"]


def test_script_heredoc_and_stop(store):
    out, edited = run(store, "add agenda <<EOF\n2026-10-10 Sa Anna\n2026-10-11 Su Rest\nEOF\nview agenda")
    assert edited and "added 2 line(s)" in out and "2026-10-11 Su Rest" in out
    out, edited = run(store, "delete agenda nothing\nview agenda")
    assert "error: no such line" in out and "$ view" not in out and not edited
    assert store.commit("test") and store.git("log", "--oneline").stdout.count("\n") == 2
    (store.root / "inventory.yaml").write_text("x\n")  # the user's own file beside the data files
    assert not store.commit("test") and "inventory.yaml" in store.git("status", "--short").stdout


def test_reply_blocks():
    from pa.agent import scripts
    assert scripts("ok\n```sh\nview todo\n```\ndone") == ["view todo\n"]
    assert scripts("```sh\nview todo") == ["view todo"]  # unclosed
    assert scripts("```delete agenda 2026-10-13 Tu 08:30 Physio\n```") == ["delete agenda 2026-10-13 Tu 08:30 Physio\n"]
    assert scripts('```replace\ntodo "a" "b"\n```') == ['replace todo "a" "b"\n']
    assert scripts("```python\nprint(1)\n```") == []
    assert scripts("```\nview todo\n```") == ["view todo\n"]
    assert scripts("Next week:\n```\n2026-10-12 Mo 10:00 Teammeeting\n```") == []  # quoted lines, not commands


def test_grep_either_order(store):
    store.file("todo").add(["2026-10-08 Buy milk +shopping"])
    assert run(store, "grep todo milk")[0] == run(store, "grep Milk todo.txt")[0].replace("Milk todo.txt", "todo milk")
    assert "Buy milk" in run(store, 'grep -n "Buy milk" todo')[0]
    assert "Buy milk" in run(store, "grep todo *milk*")[0]  # a shell glob, not a regex
    assert "Buy milk" in run(store, "grep todo *Buy*")[0]


def test_vocabulary_recent_first_and_new_tags(store):
    finance = store.file("finance")
    finance.add(["2026-05-01 -10.00 car old", "2026-10-01 -5.00 food a", "2026-10-02 -6.00 food b", "2026-10-03 -7.00 sport c"])
    assert finance.vocabulary() == "category food (2), sport (1)"  # car is older than 90 days
    todo = store.file("todo")
    assert todo.add(["2026-10-08 Buy milk +shopping"]) == ["new tag +shopping"]
    assert todo.add(["2026-10-09 Buy bread +shopping @town"]) == ["new tag @town"]
    assert todo.vocabulary() == "tags +shopping (2), @town (1)"


def test_grep_all_files_nearest_first(store):
    store.file("agenda").add([f"2026-10-{d:02} {dates.weekday(f'2026-10-{d:02}')} Jack {d}" for d in range(1, 21)])
    store.file("notes").add(["## 2026-10-07 Meeting with Jack #work", "Budget open."])
    store.file("contacts").add(["Jack Miller: colleague", "Anna Berg: sister"])
    out, edited = run(store, "grep * jack", loaded=["todo"])
    assert out == "\n".join([
        "$ grep * jack", "agenda.txt:",
        "2026-10-09 Fr Jack 9", "2026-10-10 Sa Jack 10", "2026-10-11 Su Jack 11", "2026-10-12 Mo Jack 12", "2026-10-13 Tu Jack 13",
        "(15 more: grep agenda jack)", "",
        "contacts.txt:", "Jack Miller: colleague", "",
        "notes.txt:", "## 2026-10-07 Meeting with Jack #work", "Budget open."])
    assert run(store, 'grep "Jack Miller" *')[0].endswith("contacts.txt:\nJack Miller: colleague")


def test_date(store):  # today is Fr 2026-10-09
    out, edited = run(store, "date +6w\ndate 2026-10-04\ndate today\ndate 2026-10-09 2026-11-05")
    assert not edited and out == "\n\n".join([
        "$ date +6w\nFr 2026-11-20, in 42 days", "$ date 2026-10-04\nSu 2026-10-04, 5 days ago",
        "$ date today\nFr 2026-10-09, today", "$ date 2026-10-09 2026-11-05\nFr 2026-10-09 to Th 2026-11-05: 27 days"])
    assert "error: not a date: Christmas" in run(store, "date Christmas")[0]
