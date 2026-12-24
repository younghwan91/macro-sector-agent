"""L1 계측 — 퇴출 집계의 단위와 실물 참조 캐시 서명."""

from __future__ import annotations

import duckdb
import pandas as pd

from msa.data.store import ENTRY_ACTIONS, EXIT_ACTIONS
from msa.l1 import fundamentals
from msa.l1.physical import PhysicalBundle, PhysicalSeries


def test_an_acquired_company_is_one_exit_not_two() -> None:
    """인수된 회사는 같은 날 `acquisitionby` 와 `delisted` 두 행을 갖는다."""
    con = duckdb.connect()
    con.register("members", pd.DataFrame({"ticker": ["A", "B", "C"], "theme": "t"}))
    con.register(
        "actions",
        pd.DataFrame(
            [
                ("A", "2024-03-05", "acquisitionby"),
                ("A", "2024-03-05", "delisted"),
                ("B", "2024-03-20", "delisted"),
                ("C", "2024-03-11", "listed"),
            ],
            columns=["ticker", "date", "action"],
        ).astype({"date": "datetime64[ns]"}),
    )
    sql = fundamentals._ACTIONS_SQL.format(
        exits=",".join(f"'{a}'" for a in EXIT_ACTIONS),
        entries=",".join(f"'{a}'" for a in ENTRY_ACTIONS),
    )
    row = con.execute(sql).df().iloc[0]
    assert (row["exits"], row["entries"]) == (2, 1)


def _bundle(value: float, *, symbol: str = "X") -> PhysicalBundle:
    s = pd.Series([1.0, value], index=pd.to_datetime(["2024-01-31", "2024-02-29"]))
    ok = PhysicalSeries(symbol, "manual", "price", "ok", s)
    return PhysicalBundle(refs={"t": ok}, cpi=PhysicalSeries("CPIAUCSL", "fred", "?", "ok", s))


def test_physical_signature_changes_with_values_and_symbol() -> None:
    """상태가 같아도 값이나 심볼이 바뀌면 지표 캐시가 무효가 되어야 한다."""
    base = _bundle(2.0).status_signature()
    assert base == _bundle(2.0).status_signature()
    assert base != _bundle(3.0).status_signature()
    assert base["t"] != _bundle(2.0, symbol="Y").status_signature()["t"]
