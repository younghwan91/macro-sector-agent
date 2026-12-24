"""PIT 환율과 생존 편향 감사 — 합성 데이터로 CI 에서 돈다."""

from __future__ import annotations

from typing import Any

import duckdb
import numpy as np
import pandas as pd

from msa.data import pit, universe


def test_half_reported_debt_is_not_an_exchange_rate() -> None:
    """USD 기업의 유동 차입금만 비면 60/100 이 "환율 0.6" 이 되어 부채비율이 줄어들었다."""
    q = pd.DataFrame(
        {
            "ticker": "US",
            "calendardate": pd.to_datetime(["2025-06-30", "2025-09-30"]),
            "debt": [100.0, 100.0],
            "debtc": [40.0, np.nan],
            "debtnc": [60.0, 60.0],
        }
    )
    got = pit.reporting_fx(q)
    assert list(got["fx"]) == [1.0, 1.0]
    assert list(got["fx_basis"]) == ["derived", "carried"]
    sql = f"select {pit.reporting_fx_sql()} as fx from q order by calendardate"
    con = duckdb.connect()
    con.register("q", q.assign(debtc=[40.0, None]))
    assert [r[0] for r in con.execute(sql).fetchall()] == [1.0, 1.0]


def test_missing_delisted_stock_fails_the_audit() -> None:
    class FakeStore:
        def actions(self, **_: Any) -> pd.DataFrame:
            return pd.DataFrame({"ticker": ["DEAD", "GONE", "ETF"]})

        def tickers_with_prices(self, *_: Any) -> set[str]:
            return {"DEAD"}

    meta = pd.DataFrame(
        {
            "ticker": ["DEAD", "GONE", "ETF"],
            "category": ["Domestic Common Stock", "Domestic Common Stock", "ETF"],
        }
    )
    c = universe.audit_delisted_included(FakeStore(), "2020-01-01", "2026-01-01", meta=meta)
    assert c.delisted_missing == ["GONE"]
    assert not c.ok
    assert c.excluded_non_equity == {"ETF": 1}
