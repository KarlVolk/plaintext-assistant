import datetime as dt

import pytest

from pa import dates, recur
from pa.commands import run
from pa.formats import load_all
from pa.store import Rejected, Store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 9, 10, 0))  # Fr
    s = Store(tmp_path / "data", load_all())
    s.init()
    return s


def lunch(day: int) -> str:
    d = dt.date(2026, 10, day)
    return f"{d} {dates.WD[d.weekday()]} 12:00-12:45 Lunch"


def test_weekdays():
    assert recur.weekdays("Mo-Fr,Su") == {0, 1, 2, 3, 4, 6}
    assert recur.weekdays("Sa-Mo") == {5, 6, 0}


def test_fills_through_next_week_and_skips_overlaps(store):
    store.file("agenda").add(["2026-10-10 Sa Anna's birthday", "2026-10-13 Tu 12:30 Dentist"])
    out, _ = run(store, "add recurring Mo-Su 12:00-12:45 Lunch")
    agenda = store.file("agenda").lines()
    assert [l for l in agenda if "Lunch" in l] == [lunch(d) for d in (9, 10, 11, 12, 14, 15, 16, 17, 18)]
    assert "skipped 2026-10-13 Tu 12:00-12:45 Lunch (overlaps 2026-10-13 Tu 12:30 Dentist)" in out
    assert recur.sync(store) == []  # nothing new on the same day


def test_sparse_rule_gets_two_occurrences(store):
    run(store, "add recurring We 19:30 Choir every:4w from:2026-10-14")
    assert store.file("agenda").lines() == ["2026-10-14 We 19:30 Choir", "2026-11-11 We 19:30 Choir"]


def test_deleted_occurrence_stays_deleted_and_horizon_moves(store, monkeypatch):
    run(store, "add recurring Mo 07:00 Run")
    assert store.file("agenda").lines() == ["2026-10-12 Mo 07:00 Run", "2026-10-19 Mo 07:00 Run"]
    store.file("agenda").delete("2026-10-12 Mo 07:00 Run")
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 12, 6, 0))
    assert recur.sync(store) == []  # the deleted one is not written again
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 19, 8, 0))
    assert recur.sync(store) == ["+ 2026-10-26 Mo 07:00 Run"]
    assert store.file("agenda").lines() == ["2026-10-19 Mo 07:00 Run", "2026-10-26 Mo 07:00 Run"]


def test_changed_rule_replaces_untouched_future_lines(store, monkeypatch):
    run(store, "add recurring Mo,Th 07:00 Run")
    agenda = store.file("agenda")
    agenda.replace("2026-10-15 Th 07:00 Run", "2026-10-15 Th 08:00 Run")  # moved by the user
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 13, 8, 0))
    run(store, 'replace recurring "Mo,Th 07:00 Run" "Th 06:30 Run"')
    assert agenda.lines() == [
        "2026-10-12 Mo 07:00 Run",  # past: stays
        "2026-10-15 Th 06:30 Run",
        "2026-10-15 Th 08:00 Run",  # edited: stays
        "2026-10-22 Th 06:30 Run",
    ]
    run(store, 'delete recurring "Th 06:30 Run"')
    assert agenda.lines() == ["2026-10-12 Mo 07:00 Run", "2026-10-15 Th 08:00 Run"]


def test_rule_checks(store):
    f = store.file("recurring")
    with pytest.raises(Rejected, match="every: needs from:"):
        f.add(["We 19:30 Choir every:2w"])
    with pytest.raises(Rejected, match="every: must be a number of weeks"):
        f.add(["We 19:30 Choir every:14d from:2026-10-14"])
    with pytest.raises(Rejected, match="until: must be a date"):
        f.add(["Tu 08:30 Physio until:December"])
    f.add(["Tu 08:30 Physio until:2026-10-14 where:Clinic"])
    recur.sync(store)
    assert store.file("agenda").lines() == ["2026-10-13 Tu 08:30 Physio where:Clinic"]
