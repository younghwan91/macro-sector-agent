"""Pure helpers of `msa.data.store`: source note, WHERE builder, date coercion, read guard."""

from __future__ import annotations

import logging
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from msa.data.store import (
    ShortRead,
    _as_date,
    _guard,
    _in_clause,
    _ticker_date_where,
    store_note,
)

# ---------------------------------------------------------------- store_note


def test_survivorship_free_store_has_only_the_source() -> None:
    assert store_note({"source": "free", "survivorship_free": "true"}) == "스토어 출처: free"


def test_survivorship_flag_must_be_exactly_lowercase_true() -> None:
    # store.py:131 compares with the string "true"; anything else is flagged
    note = store_note({"source": "free", "survivorship_free": "True"})
    assert note is not None and "백테스트 불가" in note


def test_missing_source_is_question_mark_and_provider_is_named() -> None:
    note = store_note({"price_provider": "p"})
    assert note is not None
    assert note.startswith("스토어 출처: ? · 가격 p · ")


def test_synthetic_note_ignores_other_keys() -> None:
    a = store_note({"source": "synthetic"})
    b = store_note({"source": "synthetic", "price_provider": "x", "survivorship_free": "true"})
    assert a == b and a is not None and "synthetic" in a


# ---------------------------------------------------------------- WHERE builder


def test_in_clause_accepts_tuples_and_returns_a_list() -> None:
    assert _in_clause("ticker", ("A",)) == ("ticker in (?)", ["A"])


def test_where_end_only() -> None:
    assert _ticker_date_where(None, None, "2020-12-31") == ("where date <= ?", ["2020-12-31"])


def test_where_dates_are_stringified() -> None:
    where, params = _ticker_date_where(None, date(2020, 1, 1), None)
    assert where == "where date >= ?" and params == ["2020-01-01"]


def test_where_combines_tickers_and_dates_in_order() -> None:
    where, params = _ticker_date_where(iter(["a"]), "2020-01-01", "2020-12-31")
    assert where == "where ticker in (?) and date >= ? and date <= ?"
    assert params == ["A", "2020-01-01", "2020-12-31"]


def test_empty_ticker_generator_is_an_error_too() -> None:
    with pytest.raises(ValueError, match="tickers"):
        _ticker_date_where(iter([]), None, None)


# ---------------------------------------------------------------- _as_date


@pytest.mark.parametrize(
    "v",
    [
        date(2026, 1, 2),
        datetime(2026, 1, 2, 3, 4),
        pd.Timestamp("2026-01-02 10:00"),
        "2026-01-02",
        np.datetime64("2026-01-02T05:00"),
    ],
)
def test_as_date_normalises_to_plain_date(v: object) -> None:
    got = _as_date(v)
    assert got == date(2026, 1, 2)
    assert type(got) is date


# ---------------------------------------------------------------- _guard


def test_guard_counts_zero_tickers_when_column_is_absent() -> None:
    with pytest.raises(ShortRead, match="종목 0개"):
        _guard(pd.DataFrame({"x": [1]}), "prices", min_rows=1, expect_tickers=1)


def test_guard_zero_minimums_accept_an_empty_frame() -> None:
    _guard(pd.DataFrame({"ticker": []}), "prices", min_rows=0, expect_tickers=0)


def test_guard_requested_tickers_are_matched_case_insensitively(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        _guard(pd.DataFrame({"ticker": ["AAPL"]}), "prices", min_rows=1, requested=["aapl"])
    assert "결과에 없다" not in caplog.text


def test_guard_expected_absence_is_logged_at_debug_only(caplog: pytest.LogCaptureFixture) -> None:
    df = pd.DataFrame({"ticker": ["A"]})
    with caplog.at_level(logging.DEBUG):
        _guard(df, "prices", min_rows=1, requested=["A", "ZZZZ"], absent_expected=True)
    hits = [r for r in caplog.records if "ZZZZ" in r.getMessage()]
    assert hits and all(r.levelno == logging.DEBUG for r in hits)


def test_guard_long_absent_list_says_how_many_were_cut(caplog: pytest.LogCaptureFixture) -> None:
    requested = [f"T{i:02d}" for i in range(25)]
    with caplog.at_level(logging.WARNING):
        _guard(pd.DataFrame({"ticker": ["A"]}), "prices", min_rows=1, requested=requested)
    warns = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    # store.py:_ABSENT_LOG_LIMIT is 20 -> 5 more are summarised, not hidden
    assert "요청한 25 종목 중 25 종목" in warns[0]
    assert "외 5개" in warns[0]
    assert "T19" in warns[0] and "T20" not in warns[0]


def test_guard_empty_frame_reports_every_requested_ticker(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        _guard(pd.DataFrame({"ticker": []}), "prices", min_rows=0, requested=["X"])
    assert "X" in caplog.text and "결과에 없다" in caplog.text
