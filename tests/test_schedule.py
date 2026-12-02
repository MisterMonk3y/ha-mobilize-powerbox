"""Conversion des plages locales Europe/Paris vers le format UTC du cloud."""
from __future__ import annotations

from datetime import date

import pytest

WINTER = [{"start": "01:04", "end": "07:04"}, {"start": "15:04", "end": "17:04"}]
SUMMER = [{"start": "01:34", "end": "07:04"}, {"start": "15:34", "end": "18:04"}]
# Valeur envoyée par l'appli le 02/12/2026 (capture)
CAPTURED_WINTER = (
    "2026-12-02T00:04:00.000Z,2026-12-02T06:04:00.000Z,"
    "2026-12-02T14:04:00.000Z,2026-12-02T16:04:00.000Z"
)


def test_winter_matches_capture(schedule):
    slots = schedule.validate_slots(WINTER)
    assert schedule.slots_to_cloud_dates(slots, date(2026, 12, 2)) == CAPTURED_WINTER


def test_summer_slot_crosses_utc_midnight(schedule):
    """01:34 à Paris en été (UTC+2) = 23:34Z la veille."""
    slots = schedule.validate_slots(SUMMER)
    dates = schedule.slots_to_cloud_dates(slots, date(2026, 7, 1))
    assert dates == (
        "2026-06-30T23:34:00.000Z,2026-07-01T05:04:00.000Z,"
        "2026-07-01T13:34:00.000Z,2026-07-01T16:04:00.000Z"
    )
    assert schedule.utc_slots(dates) == [
        {"start": "13:34", "end": "16:04"},
        {"start": "23:34", "end": "05:04"},
    ]
    # Relu avec le décalage d'été, on retrouve les heures locales
    assert schedule.cloud_dates_to_local(dates, date(2026, 7, 1)) == SUMMER


def test_same_local_slots_shift_by_one_hour_between_seasons(schedule):
    slots = schedule.validate_slots(WINTER)
    winter = schedule.cloud_dates_key(schedule.slots_to_cloud_dates(slots, date(2026, 12, 2)))
    summer = schedule.cloud_dates_key(schedule.slots_to_cloud_dates(slots, date(2026, 7, 1)))
    assert winter == (("00:04", "06:04"), ("14:04", "16:04"))
    assert summer == (("13:04", "15:04"), ("23:04", "05:04"))


def test_app_bug_utc_frozen_after_dst_change(schedule):
    """Le planning d'hiver figé en UTC décale d'une heure en été (bug de l'appli)."""
    assert schedule.cloud_dates_to_local(CAPTURED_WINTER, date(2027, 4, 1)) == [
        {"start": "02:04", "end": "08:04"},
        {"start": "16:04", "end": "18:04"},
    ]


def test_dst_switch_days_use_offset_of_each_instant(schedule):
    # Passage à l'heure d'hiver le 25/10/2026 à 03:00 : 01:04 est encore en UTC+2
    slots = schedule.validate_slots(WINTER)
    key = schedule.cloud_dates_key(schedule.slots_to_cloud_dates(slots, date(2026, 10, 25)))
    assert key == (("14:04", "16:04"), ("23:04", "06:04"))
    # Passage à l'heure d'été le 28/03/2027 à 02:00 : 01:04 est encore en UTC+1
    key = schedule.cloud_dates_key(schedule.slots_to_cloud_dates(slots, date(2027, 3, 28)))
    assert key == (("00:04", "05:04"), ("13:04", "15:04"))


def test_key_ignores_dates_and_order(schedule):
    other_day_reversed = (
        "2026-11-30T14:04:00.000Z,2026-11-30T16:04:00.000Z,"
        "2026-11-30T00:04:00.000Z,2026-11-30T06:04:00.000Z"
    )
    assert schedule.cloud_dates_key(other_day_reversed) == schedule.cloud_dates_key(
        CAPTURED_WINTER
    )


def test_local_slot_crossing_midnight(schedule):
    slots = schedule.validate_slots([{"start": "22:30", "end": "06:30"}])
    dates = schedule.slots_to_cloud_dates(slots, date(2026, 12, 2))
    assert dates == "2026-12-02T21:30:00.000Z,2026-12-03T05:30:00.000Z"
    assert schedule.cloud_dates_to_local(dates, date(2026, 12, 2)) == [
        {"start": "22:30", "end": "06:30"}
    ]


def test_slots_are_sorted(schedule):
    slots = schedule.validate_slots(list(reversed(WINTER)))
    assert [slot.as_dict() for slot in slots] == WINTER


@pytest.mark.parametrize(
    "slots",
    [
        [],
        "01:00-02:00",
        [{"start": "01:00"}],
        [{"start": "1h", "end": "02:00"}],
        [{"start": "24:00", "end": "02:00"}],
        [{"start": "01:60", "end": "02:00"}],
        [{"start": "03:00", "end": "03:00"}],
    ],
)
def test_malformed_slots_rejected(schedule, slots):
    with pytest.raises(schedule.ScheduleError):
        schedule.validate_slots(slots)


@pytest.mark.parametrize(
    "slots",
    [
        [{"start": "01:00", "end": "07:00"}, {"start": "06:00", "end": "08:00"}],
        [{"start": "01:00", "end": "07:00"}, {"start": "02:00", "end": "03:00"}],
        [{"start": "22:00", "end": "02:00"}, {"start": "01:00", "end": "03:00"}],
        [{"start": "22:00", "end": "02:00"}, {"start": "23:00", "end": "23:30"}],
    ],
)
def test_overlapping_slots_rejected(schedule, slots):
    with pytest.raises(schedule.ScheduleError, match="chevauchent"):
        schedule.validate_slots(slots)


def test_adjacent_slots_allowed(schedule):
    slots = schedule.validate_slots(
        [{"start": "01:00", "end": "07:00"}, {"start": "07:00", "end": "08:00"}]
    )
    assert len(slots) == 2


def test_hhmmss_accepted(schedule):
    """schedule.get_schedule renvoie des heures HH:MM:SS."""
    slots = schedule.validate_slots([{"start": "01:04:00", "end": "07:04:00"}])
    assert slots[0].as_dict() == {"start": "01:04", "end": "07:04"}


@pytest.mark.parametrize("dates", ["2026-12-02T00:04:00.000Z", "pas une date,x"])
def test_bad_cloud_dates(schedule, dates):
    with pytest.raises(schedule.ScheduleError):
        schedule.parse_cloud_dates(dates)


def test_empty_cloud_dates(schedule):
    assert schedule.cloud_dates_key("") == ()
    assert schedule.cloud_dates_to_local(None, date(2026, 12, 2)) == []
