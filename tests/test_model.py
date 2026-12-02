from datetime import datetime, timezone

from fabtop.model import fmt_dur, is_active, parse_ts


def test_parse_ts_handles_fabric_formats():
    assert parse_ts("2026-12-02T15:08:35Z") == datetime(2026, 12, 2, 15, 8, 35, tzinfo=timezone.utc)
    # seven fractional digits and no Z, as returned by the job instances API
    assert parse_ts("2026-11-11T13:25:28.3080071") == datetime(2026, 11, 11, 13, 25, 28, 308007, tzinfo=timezone.utc)


def test_parse_ts_treats_year_one_as_missing():
    assert parse_ts("0001-01-01T00:00:00") is None
    assert parse_ts(None) is None
    assert parse_ts("garbage") is None


def test_fmt_dur():
    assert [fmt_dur(s) for s in (None, 5, 65, 3725)] == ["-", "5s", "1m05s", "1h02m"]


def test_is_active_differs_for_jobs_and_spark():
    assert is_active({"src": "job", "status": "InProgress"})
    assert not is_active({"src": "job", "status": "Completed"})
    assert is_active({"src": "livy", "status": "Busy"})
    assert not is_active({"src": "livy", "status": "Succeeded"})
