"""Edge cases for `msa.dates` (month-end grid, parsing, US session cut-off)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pandas as pd
import pytest

from msa import dates

# ---------------------------------------------------------------- month ends


def test_month_ends_empty_when_start_after_end() -> None:
    assert len(dates.month_ends("2024-03-31", "2024-01-31")) == 0


def test_month_ends_accepts_date_objects_across_year_end() -> None:
    idx = dates.month_ends(date(2023, 11, 30), date(2024, 1, 31))
    assert list(idx.strftime("%Y-%m-%d")) == ["2023-11-30", "2023-12-31", "2024-01-31"]


def test_month_ends_start_mid_month_end_before_month_end() -> None:
    # dates.py:28 the last month is excluded when `end` is not a month end
    assert dates.month_ends("2024-01-15", "2024-01-30").tolist() == []


def test_month_end_label_handles_leap_years() -> None:
    assert dates.month_end_label("2024-02-10") == pd.Timestamp("2024-02-29")
    assert dates.month_end_label("2023-02-10") == pd.Timestamp("2023-02-28")
    assert dates.month_end_label(date(2024, 12, 1)) == pd.Timestamp("2024-12-31")


def test_last_month_end_on_first_day_and_year_boundary() -> None:
    assert dates.last_month_end("2024-03-01") == pd.Timestamp("2024-02-29")
    assert dates.last_month_end(date(2026, 1, 15)) == pd.Timestamp("2025-12-31")
    assert dates.last_month_end("2025-12-31") == pd.Timestamp("2025-12-31")


def test_months_between_same_month_and_across_years() -> None:
    assert dates.months_between(date(2026, 5, 1), date(2026, 5, 31)) == 0
    assert dates.months_between(date(2024, 12, 31), date(2026, 1, 1)) == 13


# ---------------------------------------------------------------- parse_date


def test_parse_date_rejects_empty_and_impossible_dates() -> None:
    with pytest.raises(ValueError, match="날짜 형식"):
        dates.parse_date("")
    with pytest.raises(ValueError, match="날짜 형식"):
        dates.parse_date("2026-02-30")


def test_parse_date_with_no_formats_always_refuses() -> None:
    with pytest.raises(ValueError, match="날짜 형식"):
        dates.parse_date("2026-01-01", formats=())


def test_parse_date_tries_formats_in_order() -> None:
    fmts = ("%Y/%m/%d", "%Y-%m-%d")
    assert dates.parse_date("2026-01-02", formats=fmts) == date(2026, 1, 2)
    assert dates.parse_date("2026/01/02", formats=fmts) == date(2026, 1, 2)


def test_asof_or_today_still_validates_non_blank_input() -> None:
    with pytest.raises(ValueError, match="날짜 형식"):
        dates.asof_or_today("not-a-date")


# ---------------------------------------------------------------- last_possible_us_session


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        # 2026-08-26 (Wed) 16:00 EDT == 20:00 UTC; `hour < 16` is False at 16:00
        (datetime(2026, 8, 26, 20, 0, tzinfo=UTC), date(2026, 8, 26)),
        # one minute earlier the session is still open
        (datetime(2026, 8, 26, 19, 59, tzinfo=UTC), date(2026, 8, 25)),
        # 2026-01-06 (Tue) is EST (UTC-5): 16:00 ET == 21:00 UTC
        (datetime(2026, 1, 6, 21, 0, tzinfo=UTC), date(2026, 1, 6)),
        (datetime(2026, 1, 6, 20, 59, tzinfo=UTC), date(2026, 1, 5)),
        # Sat 2026-08-29 18:00 EDT and Sun 2026-08-30 18:00 EDT -> Fri 2026-08-28
        (datetime(2026, 8, 29, 22, 0, tzinfo=UTC), date(2026, 8, 28)),
        (datetime(2026, 8, 30, 22, 0, tzinfo=UTC), date(2026, 8, 28)),
        # 2026-08-31 03:00 UTC == 2026-08-30 23:00 EDT (Sunday) -> Fri 2026-08-28
        (datetime(2026, 8, 31, 3, 0, tzinfo=UTC), date(2026, 8, 28)),
    ],
)
def test_last_possible_us_session_cutoffs(utc: datetime, expected: date) -> None:
    assert dates.last_possible_us_session(utc) == expected
