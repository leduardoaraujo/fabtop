from datetime import datetime, timedelta, timezone

from fabtop.series import MINUTE, bucket_starts, concurrency, floor_time, hourly_outcomes, per_bucket

NOW = datetime(2026, 12, 2, 15, 30, 20, tzinfo=timezone.utc)


def run(start_min_ago, end_min_ago=None, status="Completed", src="job"):
    return {
        "src": src, "status": status,
        "start": NOW - timedelta(minutes=start_min_ago),
        "end": None if end_min_ago is None else NOW - timedelta(minutes=end_min_ago),
    }


def test_bucket_starts_end_at_current_minute():
    starts = bucket_starts(NOW, 3, MINUTE)
    assert starts[-1] == floor_time(NOW, MINUTE) == datetime(2026, 12, 2, 15, 30, tzinfo=timezone.utc)
    assert starts[0] == starts[-1] - 2 * MINUTE


def test_concurrency_counts_overlapping_runs():
    # 15:25:20-15:28:20, 15:27:20-now (running), and one long before the window
    runs = [run(5, 2), run(3, None, status="InProgress"), run(60, 50)]
    # last 6 one-minute buckets: 15:25 .. 15:30; both overlap in 15:27 and 15:28
    assert concurrency(runs, NOW, 6) == [1, 1, 2, 2, 1, 1]


def test_per_bucket_reads_aggregates_and_fills_gaps():
    m = floor_time(NOW, MINUTE)
    minutes = {m: (7, 1500.0), m - MINUTE * 2: (3, 200.0)}
    assert per_bucket(minutes, NOW, 3) == [3.0, 0.0, 7.0]
    assert per_bucket(minutes, NOW, 3, field=1) == [200.0, 0.0, 1500.0]


def test_hourly_outcomes_split_ok_and_failed_and_skip_running():
    runs = [run(10, 5), run(20, 15, status="Failed"), run(70, 65), run(2, None, status="InProgress"),
            run(30, 20, status="Failed", src="livy")]
    assert hourly_outcomes(runs, NOW, hours=2) == [(1, 0), (1, 2)]
