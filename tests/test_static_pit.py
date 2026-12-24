"""Edge cases for `msa.data.pit`: SQL fragments, first-reported rule, TTM span, freshness."""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
import pytest

from msa.data import pit

# ---------------------------------------------------------------- SQL fragments

F = pit.TtmField("a", "abs(a)", "a_ttm", "n_a4")


def test_ttm_window_sql_sums_expr_and_counts_col() -> None:
    want = "        sum(abs(a)) over w4 as a_ttm, count(a) over w4 as n_a4"
    assert pit.ttm_window_sql([F]) == want
    assert pit.ttm_window_sql(()) == ""


def test_ttm_valid_case_sql_shape() -> None:
    sql = pit.ttm_valid_case_sql(F, 365)
    assert sql.startswith("case when n_a4 = 4 and cd_3back >= calendardate - interval 365 day\n")
    assert sql.endswith("then a_ttm end as a_ttm")


def test_ttm_valid_replace_sql_joins_each_field() -> None:
    g = pit.TtmField("b", "b", "b_ttm", "n_b4")
    sql = pit.ttm_valid_replace_sql([F, g], 300)
    parts = sql.split(",\n        ")
    assert parts == [pit.ttm_valid_case_sql(F, 300), pit.ttm_valid_case_sql(g, 300)]
    assert pit.ttm_valid_replace_sql([], 300) == ""


def test_first_reported_sql_appends_where_extra_and_custom_from() -> None:
    sql = pit.first_reported_quarterly_sql(
        "f.ticker", from_clause="fundamentals_x f", where_extra=" and f.datekey <= '2024-01-01'"
    )
    assert "from fundamentals_x f" in sql
    assert "f.calendardate is not null and f.datekey <= '2024-01-01'\n)" in sql
    assert sql.endswith("q as (select * exclude (rn) from q0 where rn = 1)")


def test_l1_capex_is_summed_as_absolute_but_counted_raw() -> None:
    capex = next(f for f in pit.L1_TTM_FIELDS if f.col == "capex")
    assert capex.expr == "abs(capex)" and capex.out == "capex_ttm" and capex.n == "n_capex4"
    assert len(pit.L1_TTM_FIELDS) == 8 and len(pit.L3_TTM_FIELDS) == 4


# ---------------------------------------------------------------- pit_quarterly


def _row(ticker: str, cd: str, dk: str | None, **vals: float) -> dict[str, object]:
    return {"ticker": ticker, "calendardate": cd, "datekey": dk, **vals}


def test_asof_equal_to_datekey_is_included() -> None:
    f = pd.DataFrame([_row("A", "2024-03-31", "2024-05-01", revenue=1.0)])
    assert len(pit.pit_quarterly(f, asof="2024-05-01")) == 1
    assert pit.pit_quarterly(f, asof="2024-04-30").empty


def test_without_dimension_column_nothing_is_filtered_by_dimension() -> None:
    f = pd.DataFrame(
        [
            _row("A", "2024-03-31", "2024-05-01", revenue=1.0),
            _row("A", "2024-06-30", "2024-08-01", revenue=2.0),
        ]
    )
    assert pit.pit_quarterly(f, asof=None)["revenue"].tolist() == [1.0, 2.0]


def test_rows_with_missing_dates_are_dropped() -> None:
    f = pd.DataFrame(
        [
            _row("A", "2024-03-31", None, revenue=1.0),
            _row("A", "2024-06-30", "2024-08-01", revenue=2.0),
        ]
    )
    q = pit.pit_quarterly(f, asof=None)
    assert q["revenue"].tolist() == [2.0]


def test_output_sorted_by_ticker_then_calendardate_with_fresh_index() -> None:
    f = pd.DataFrame(
        [
            _row("B", "2024-03-31", "2024-05-01", revenue=3.0),
            _row("A", "2024-06-30", "2024-08-01", revenue=2.0),
            _row("A", "2024-03-31", "2024-05-01", revenue=1.0),
        ]
    )
    q = pit.pit_quarterly(f, asof=None)
    assert q["ticker"].tolist() == ["A", "A", "B"]
    assert q["revenue"].tolist() == [1.0, 2.0, 3.0]
    assert q.index.tolist() == [0, 1, 2]


def test_first_report_wins_even_if_listed_later() -> None:
    f = pd.DataFrame(
        [
            _row("A", "2024-03-31", "2024-09-01", revenue=99.0),  # restatement
            _row("A", "2024-03-31", "2024-05-01", revenue=1.0),  # first report
        ]
    )
    assert pit.pit_quarterly(f, asof=None)["revenue"].tolist() == [1.0]


def test_missing_columns_are_all_named() -> None:
    with pytest.raises(KeyError, match="calendardate") as exc:
        pit.pit_quarterly(pd.DataFrame({"ticker": ["A"]}), asof=None)
    assert "datekey" in str(exc.value)


def test_pit_quarterly_does_not_mutate_input() -> None:
    f = pd.DataFrame([_row("A", "2024-03-31", "2024-05-01", revenue=1.0)])
    pit.pit_quarterly(f, asof=None)
    assert f.loc[0, "calendardate"] == "2024-03-31"


# ---------------------------------------------------------------- add_ttm


def _q(ticker: str, values: list[float], start: str = "2023-03-31") -> pd.DataFrame:
    cds = pd.date_range(start, periods=len(values), freq="QE")
    return pd.DataFrame({"ticker": ticker, "calendardate": cds, "revenue": values})


def test_span_boundary_is_inclusive() -> None:
    # 2023-03-31 -> 2023-12-31 is exactly 275 days; pit.py:144 uses `>=`
    q = _q("A", [1.0, 2.0, 3.0, 4.0])
    assert pit.add_ttm(q, ["revenue"], span_days=275)["revenue_ttm"].iloc[3] == 10.0
    assert np.isnan(pit.add_ttm(q, ["revenue"], span_days=274)["revenue_ttm"].iloc[3])


def test_a_missing_quarter_value_voids_every_window_containing_it() -> None:
    q = _q("A", [1.0, np.nan, 3.0, 4.0, 5.0, 6.0])
    ttm = pit.add_ttm(q, ["revenue"], span_days=400)["revenue_ttm"]
    assert ttm.iloc[:5].isna().all()  # rows 3 and 4 include the NaN quarter
    assert ttm.iloc[5] == 18.0  # 3 + 4 + 5 + 6


def test_windows_do_not_cross_tickers() -> None:
    q = pit.pit_quarterly(
        pd.concat(
            [
                _q("A", [1.0, 2.0, 3.0, 4.0]).assign(datekey=pd.Timestamp("2025-01-01")),
                _q("B", [10.0, 20.0, 30.0]).assign(datekey=pd.Timestamp("2025-01-01")),
            ]
        ),
        asof=None,
    )
    out = pit.add_ttm(q, ["revenue"], span_days=400)
    a = out.loc[out["ticker"] == "A", "revenue_ttm"]
    b = out.loc[out["ticker"] == "B", "revenue_ttm"]
    assert a.iloc[3] == 10.0
    assert b.isna().all()  # B has only three quarters of its own


def test_add_ttm_leaves_input_untouched() -> None:
    q = _q("A", [1.0, 2.0, 3.0, 4.0])
    pit.add_ttm(q, ["revenue"], span_days=400)
    assert "revenue_ttm" not in q.columns


# ---------------------------------------------------------------- latest_fresh_rows


def test_freshness_boundary_is_inclusive() -> None:
    q = _q("A", [1.0, 2.0, 3.0, 4.0], start="2024-03-31")  # last = 2024-12-31
    # 2025-03-31 - 3 months == 2024-12-31 -> still fresh
    assert list(pit.latest_fresh_rows(q, "2025-03-31", stale_months=3).index) == ["A"]
    # 2025-04-01 - 3 months == 2025-01-01 -> stale
    assert pit.latest_fresh_rows(q, "2025-04-01", stale_months=3).empty


def test_freshness_is_per_ticker() -> None:
    q = pd.concat(
        [
            _q("OLD", [1.0], start="2020-03-31"),
            _q("NEW", [1.0, 2.0], start="2024-09-30"),
        ],
        ignore_index=True,
    )
    fresh = pit.latest_fresh_rows(q, "2025-01-15", stale_months=6)
    assert list(fresh.index) == ["NEW"]
    assert fresh.loc["NEW", "revenue"] == 2.0


# ---------------------------------------------------------------- reporting_fx


def _fx_frame() -> pd.DataFrame:
    cd = pd.to_datetime(["2025-06-30", "2025-09-30", "2025-12-31"])
    return pd.concat(
        [
            # KRW filer: no usable split in the middle quarter, so the earlier rate carries on
            pd.DataFrame(
                {
                    "ticker": "KR",
                    "calendardate": cd,
                    "debt": [2.0, 2.0, 2.0],
                    "debtc": [1000.0, np.nan, 1500.0],
                    "debtnc": [1000.0, np.nan, 1500.0],
                }
            ),
            pd.DataFrame(
                {
                    "ticker": "US",
                    "calendardate": cd,
                    "debt": 10.0,
                    "debtc": 4.0,
                    "debtnc": 6.0,
                }
            ),
            pd.DataFrame(
                {"ticker": "NODEBT", "calendardate": cd, "debt": 0.0, "debtc": 0.0, "debtnc": 0.0}
            ),
        ],
        ignore_index=True,
    )


def test_reporting_fx_derives_carries_forward_and_never_looks_ahead() -> None:
    q = _fx_frame()
    got = pit.reporting_fx(q)
    assert list(got["fx"]) == [1000.0, 1000.0, 1500.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
    assert (
        list(got["fx_basis"])
        == ["derived", "carried", "derived"] + ["derived"] * 3 + ["assumed"] * 3
    )
    # a first quarter without a split must not borrow the later rate
    late = q.loc[q["ticker"] == "KR"].iloc[1:].reset_index(drop=True)
    assert list(pit.reporting_fx(late)["fx"]) == [1.0, 1500.0]


def test_reporting_fx_sql_matches_pandas() -> None:
    q = _fx_frame()
    con = duckdb.connect()
    con.register("q", q)
    sql = f"select {pit.reporting_fx_sql()} as fx from q order by ticker, calendardate"
    want = pit.reporting_fx(q).assign(t=q["ticker"], c=q["calendardate"]).sort_values(["t", "c"])
    assert con.execute(sql).df()["fx"].tolist() == want["fx"].tolist()
