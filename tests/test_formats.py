import re

import pytest

from pa.formats import FORMATS_DIR, load, load_all
from pa.store import DataFile

FORMATS = load_all()


def examples(fmt):
    lines = re.search(r"```\n(.*?)```", fmt.prose, re.S)[1].splitlines()
    return [l for l in lines if l.strip() and (not fmt.record or fmt.is_header(l))]


def test_every_definition_loads():
    assert set(FORMATS) == {"agenda", "contacts", "finance", "notes", "preferences", "recurring", "todo"}
    assert all("---" not in fmt.prose.splitlines()[0] for fmt in FORMATS.values())


@pytest.mark.parametrize("name", sorted(FORMATS))
def test_examples_pass_grammar_and_checks(name, tmp_path):
    f = DataFile(FORMATS[name], tmp_path / "x.txt")
    for line in examples(FORMATS[name]):
        f.validate(line, [])  # raises Rejected on failure


def test_fields():
    agenda, todo, log = FORMATS["agenda"], FORMATS["todo"], load(FORMATS_DIR / "attic" / "log.md")  # parked, kept working
    assert agenda.parse("2026-10-10 Sa Anna's birthday") == {"span": "2026-10-10", "wd": "Sa", "text": "Anna's birthday"}
    assert todo.parse("x 2026-10-08 2026-10-01 Call Jack")["done"] == "2026-10-08"
    assert todo.parse("x 2026-10-08 (A) 2026-10-01 Call Jack") is None  # done drops the priority
    assert log.parse("2026-10-05 run 8.2km 45min easy")["qty"] == ["8.2km", "45min"]
    assert log.parse("2026-10-10 friends after the conference") is None  # no value: a journal entry in notes


def test_mismatch_names_the_failing_part():
    agenda, todo, finance = FORMATS["agenda"], FORMATS["todo"], FORMATS["finance"]
    assert agenda.mismatch("2026-11-03 Tue 15:00 Optician") == "at `Tue 15:00 Optician`: expected a weekday Mo Tu We Th Fr Sa Su (range: Tu-Sa)"
    assert todo.mismatch("x 2026-10-09 Buy milk") == "at `Buy milk`: expected a date YYYY-MM-DD (created)"
    assert finance.mismatch("2026-10-09 -58 car Fuel") == "at `-58 car Fuel`: expected a signed amount with two decimals, e.g. -12.50"
