import pandas as pd
import pytest

from forecast_platform.data.calendar import load_calendar, parse_calendar

YAML = """
weekend: [Saturday, Sunday]
special_days:
  holiday: [2026-03-20, 2026-04-09]
  eid: [2026-03-20, 2026-03-21]
periods:
  ramadan: [[2026-02-18, 2026-03-19]]
  summer: [[2026-07-01, 2026-08-31]]
  school_break: [[2026-03-15, 2026-03-29]]
"""


def test_priorities():
    c = parse_calendar(YAML)
    d = pd.to_datetime(["2026-03-20", "2026-04-09", "2026-04-10", "2026-03-16", "2026-03-25"])
    assert list(c.special_day(d)) == ["eid", "holiday", "none", "none", "none"]
    # ramadan beats school_break on the overlap
    assert list(c.period(d)) == ["school_break", "normal", "normal", "ramadan", "school_break"]
    assert list(c.is_weekend(pd.to_datetime(["2026-03-21", "2026-03-23"]))) == [True, False]


def test_bad_period_rejected():
    with pytest.raises(ValueError):
        parse_calendar("periods:\n  holidayz: [[2026-01-01, 2026-01-02]]")


def test_project_calendar_loads():
    c = load_calendar()
    assert c.period(pd.to_datetime(["2026-03-01"]))[0] == "ramadan"
    assert c.special_day(pd.to_datetime(["2026-05-27"]))[0] == "eid"
    assert c.special_day(pd.to_datetime(["2026-03-20"]))[0] == "eid"  # holiday + eid -> eid
