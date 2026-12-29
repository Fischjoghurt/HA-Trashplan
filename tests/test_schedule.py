from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.awb_karlsruhe.schedule import (
    Collection,
    apply_settings,
    describe,
    every_nth,
    merge,
)

DAYS = [date(2027, 1, d) for d in (1, 8, 15, 22, 29)]


def item(day, waste_type="Restabfall"):
    return Collection(waste_type, day, day)


@pytest.mark.parametrize(
    ("days", "text"),
    [
        (0, "Bio heute"),
        (1, "Bio morgen"),
        (2, "Bio in 2 Tagen"),
        (4, "Bio in 4 Tagen"),
    ],
)
def test_describe(days, text):
    assert describe(["Bio"], days) == text


def test_every_nth():
    assert every_nth(DAYS, 1, None) == DAYS
    assert every_nth(DAYS, 2, DAYS[0]) == DAYS[::2]
    assert every_nth(DAYS, 2, DAYS[1]) == DAYS[1::2]
    assert every_nth(DAYS, 3, DAYS[1]) == [DAYS[1], DAYS[4]]
    assert every_nth([], 2, DAYS[0]) == []


def test_every_nth_start_moved_by_holiday():
    assert every_nth(DAYS, 2, date(2027, 1, 7)) == DAYS[1::2]
    assert every_nth(DAYS, 2, date(2027, 1, 9)) == DAYS[1::2]


def test_rhythm_is_stable_while_past_days_vanish_from_feed():
    settings = {"Restabfall": {"intervall": 2, "start": DAYS[0].isoformat()}}
    known = [item(d) for d in DAYS]
    for today in DAYS:
        known = merge(known, [item(d) for d in DAYS if d > today], today)
        assert [c.day for c in apply_settings(known, settings)] == DAYS[::2]


def test_merge_replaces_moved_future_day():
    known = [item(d) for d in DAYS]
    moved = date(2027, 1, 23)
    merged = merge(known, [item(moved), item(DAYS[4])], DAYS[2])
    assert [c.day for c in merged] == [*DAYS[:3], moved, DAYS[4]]


def test_only_selected_types():
    items = [item(DAYS[0]), item(DAYS[0], "Bio")]
    assert apply_settings(items, {"Bio": {"intervall": 1}}) == [items[1]]


def test_storage_roundtrip():
    start = datetime(2027, 1, 23, 11, tzinfo=ZoneInfo("Europe/Berlin"))
    timed = Collection("Schadstoffe", start, start.replace(hour=13), "Ort")
    for c in (timed, item(DAYS[0])):
        assert Collection.from_dict(c.as_dict()) == c
    # Gespeicherter und neu geladener Termin dürfen nicht doppelt erscheinen.
    assert len(merge([Collection.from_dict(timed.as_dict())], [timed], timed.day)) == 1
