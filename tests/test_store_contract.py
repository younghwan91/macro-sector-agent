"""스토어 계약 — 스키마 선언 · `store_meta` 자기 선언 · 빈 ETF 요청.

Sharadar 가 아닌 스토어(합성 데모·무료 데이터 적재)가 같은 코드 경로를 타려면 두 가지가 필요하다.
테이블·컬럼이 실제 스토어와 같아야 하고(`STORE_SCHEMA`), 크기가 다른 스토어가 자기 규모를
선언할 수 있어야 한다(`store_meta.min_tickers`) — 선언이 없으면 기존 하한(실측 43,919행 기준
10,000행)을 그대로 쓴다. 선언한 수보다 적게 읽히면 여전히 조용한 절단이다 (`CLAUDE.md` §2).
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import pytest

from msa.data.schema import STORE_META_TABLE, STORE_SCHEMA, create_tables
from msa.data.store import (
    ETF_COLUMNS,
    TICKERS_META_MIN_ROWS,
    SchemaDrift,
    ShortRead,
    Store,
    etf_prices_or_empty,
)


def _store(path: Path, *, n_tickers: int, meta: dict[str, str] | None = None) -> Path:
    con = duckdb.connect(str(path))
    create_tables(con, with_meta=meta is not None)
    for i in range(n_tickers):
        con.execute(
            "insert into tickers (ticker, category, industry, is_delisted) values (?, ?, ?, 'N')",
            [f"T{i}", "Domestic Common Stock", "Ind0"],
        )
    for k, v in (meta or {}).items():
        con.execute(f"insert into {STORE_META_TABLE} values (?, ?)", [k, v])
    con.close()
    return path


def _columns(con: duckdb.DuckDBPyConnection, table: str) -> tuple[tuple[str, str], ...]:
    rows = con.execute(
        "select column_name, data_type from information_schema.columns "
        "where table_name = ? order by ordinal_position",
        [table],
    ).fetchall()
    return tuple((str(c), str(t)) for c, t in rows)


def test_created_tables_match_declared_schema(tmp_path: Path) -> None:
    con = duckdb.connect(str(tmp_path / "s.duckdb"))
    create_tables(con, with_meta=True)
    for table, cols in STORE_SCHEMA.items():
        assert _columns(con, table) == cols, table
    assert _columns(con, STORE_META_TABLE) == (("key", "VARCHAR"), ("value", "VARCHAR"))


def test_store_without_meta_keeps_sharadar_minimum(tmp_path: Path) -> None:
    with Store(_store(tmp_path / "s.duckdb", n_tickers=3)) as s:
        assert s.meta() == {}
        assert s.tickers_min_rows() == TICKERS_META_MIN_ROWS
        with pytest.raises(ShortRead):
            s.tickers_meta(min_rows=s.tickers_min_rows())


def test_declared_minimum_lets_a_small_store_through(tmp_path: Path) -> None:
    db = _store(
        tmp_path / "s.duckdb", n_tickers=3, meta={"source": "synthetic", "min_tickers": "3"}
    )
    with Store(db) as s:
        assert s.meta() == {"source": "synthetic", "min_tickers": "3"}
        assert s.tickers_min_rows() == 3
        assert len(s.tickers_meta(min_rows=s.tickers_min_rows())) == 3


def test_fewer_tickers_than_declared_is_still_short_read(tmp_path: Path) -> None:
    db = _store(tmp_path / "s.duckdb", n_tickers=3, meta={"min_tickers": "5"})
    with Store(db) as s, pytest.raises(ShortRead):
        s.tickers_meta(min_rows=s.tickers_min_rows())


@pytest.mark.parametrize("bad", ["0", "-1", "abc", ""])
def test_declared_minimum_must_be_a_positive_integer(tmp_path: Path, bad: str) -> None:
    """0 을 선언하면 절단 검사가 꺼진다 — 받지 않는다."""
    db = _store(tmp_path / "s.duckdb", n_tickers=3, meta={"min_tickers": bad})
    with Store(db) as s, pytest.raises(SchemaDrift):
        s.tickers_min_rows()


def test_membership_from_store_uses_declared_minimum(tmp_path: Path) -> None:
    from _synth_l1 import theme_record, write_themes
    from msa.themes import membership_from_store

    themes = write_themes(tmp_path, [theme_record("t0", "inventory", 0, min_constituents=1)])
    db = _store(tmp_path / "s.duckdb", n_tickers=3, meta={"min_tickers": "3"})
    with Store(db) as s:
        ms = membership_from_store(s, themes)
    assert ms.counts()["n_live"].sum() == 3


def test_empty_etf_request_returns_empty_frame_without_reading_bulk(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ETF 프록시가 없는 테마 집합은 아무것도 요청하지 않는다 — 실패도 절단도 아니다."""
    with caplog.at_level(logging.WARNING):
        df = etf_prices_or_empty([], raw_dir=tmp_path / "nowhere", cache_dir=tmp_path)
    assert df.empty
    assert list(df.columns) == list(ETF_COLUMNS)
    assert not caplog.records


@pytest.mark.data
def test_real_store_matches_declared_schema(store: Store) -> None:
    """선언한 스키마가 실제 Sharadar 스토어와 다르면 합성·무료 스토어가 다른 계약을 따르게 된다."""
    for table, cols in STORE_SCHEMA.items():
        assert tuple((c, t) for c, t in _real_columns(store, table)) == cols, table
    assert store.meta() == {}


def _real_columns(store: Store, table: str) -> list[tuple[str, str]]:
    df = store.query(
        "select column_name, data_type from information_schema.columns "
        "where table_name = ? order by ordinal_position",
        [table],
    )
    return list(zip(df["column_name"], df["data_type"], strict=True))
