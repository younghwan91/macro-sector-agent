"""비 Sharadar 스토어(합성·무료)의 경로 — 출처 표기 · 백테스트 차단 · ETF 를 스토어에서 읽기.

`docs/28` §3.3·§3.6. Sharadar 스토어(`store_meta` 없음)의 동작은 바꾸지 않는다 — 각 항목마다
그 사실도 함께 확인한다.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import duckdb
import pytest
from typer.testing import CliRunner

from msa.data.schema import STORE_META_TABLE, create_tables
from msa.data.store import (
    BacktestStoreRefused,
    SchemaDrift,
    Store,
    etf_prices_or_empty,
    require_backtest_store,
    store_note,
)


def _store(
    path: Path, meta: dict[str, str] | None, etf_rows: list[tuple[str, date, float]]
) -> Path:
    con = duckdb.connect(str(path))
    create_tables(con, with_meta=meta is not None)
    for tk, d, px in etf_rows:
        con.execute(
            "insert into prices (ticker, date, close, closeunadj, volume) values (?, ?, ?, ?, ?)",
            [tk, d, px, px * 2, 1000.0],
        )
    for k, v in (meta or {}).items():
        con.execute(f"insert into {STORE_META_TABLE} values (?, ?)", [k, v])
    con.close()
    return path


# ---------------------------------------------------------------- 출처 표기


def test_sharadar_store_has_no_note() -> None:
    assert store_note({}) is None


def test_synthetic_store_note_says_synthetic() -> None:
    note = store_note({"source": "synthetic", "min_tickers": "49"})
    assert note is not None and "synthetic" in note and "합성" in note


def test_free_store_note_names_provider_and_survivorship() -> None:
    note = store_note(
        {"source": "free", "price_provider": "yfinance", "survivorship_free": "false"}
    )
    assert note is not None
    assert "free" in note and "yfinance" in note
    assert "폐지 종목" in note


# ---------------------------------------------------------------- 백테스트 차단


@pytest.mark.parametrize(
    "meta",
    [
        {"source": "free", "survivorship_free": "false"},
        {"source": "free"},  # 선언이 없으면 생존 편향이 있다고 본다
        {"source": "synthetic"},
    ],
)
def test_backtest_refuses_declared_stores_with_survivorship_bias(
    tmp_path: Path, meta: dict[str, str]
) -> None:
    db = _store(tmp_path / "s.duckdb", meta, [])
    with pytest.raises(BacktestStoreRefused, match="백테스트"):
        require_backtest_store(db)


def test_empty_declaration_is_not_a_sharadar_store(tmp_path: Path) -> None:
    """적재가 선언 전에 끊긴 스토어가 "선언 없음 = 폐지 종목 포함" 으로 통과했다."""
    with pytest.raises(SchemaDrift, match="비어"):
        require_backtest_store(_store(tmp_path / "s.duckdb", {}, []))


@pytest.mark.parametrize("meta", [None, {"source": "x", "survivorship_free": "true"}])
def test_backtest_allows_sharadar_and_survivorship_free_stores(
    tmp_path: Path, meta: dict[str, str] | None
) -> None:
    require_backtest_store(_store(tmp_path / "s.duckdb", meta, []))


@pytest.mark.parametrize(
    "cmd",
    [
        ["backtest", "l1"],
        ["backtest", "l1-structures"],
        ["backtest", "l4"],
        ["backtest", "l4-structures"],
    ],
)
def test_backtest_cli_refuses_synthetic_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cmd: list[str]
) -> None:
    from msa.cli import app
    from msa.demo import build_store

    db, state = build_store(tmp_path)
    monkeypatch.setenv("MSA_DUCKDB", str(db))
    monkeypatch.setenv("MSA_STATE", str(state))
    r = CliRunner().invoke(app, cmd)
    assert r.exit_code == 1, r.output
    assert "백테스트" in r.output and "synthetic" in r.output


# ---------------------------------------------------------------- ETF


def test_declared_store_serves_etfs_from_prices_without_bulk(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db = _store(
        tmp_path / "s.duckdb",
        {"source": "free"},
        [("GDX", date(2026, 1, 2), 10.0), ("GDX", date(2026, 1, 5), 11.0)],
    )
    with Store(db) as s, caplog.at_level(logging.INFO):
        df = etf_prices_or_empty(["gdx"], store=s, raw_dir=tmp_path / "nowhere")
    assert df["ticker"].tolist() == ["GDX", "GDX"]
    assert df["closeadj"].tolist() == [10.0, 11.0]  # 스토어 close = 조정 종가
    assert df["close"].tolist() == [20.0, 22.0]  # 스토어 closeunadj = 원가
    assert not any("벌크" in r.getMessage() for r in caplog.records)


def test_declared_store_reports_etfs_it_does_not_have(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db = _store(tmp_path / "s.duckdb", {"source": "free"}, [("GDX", date(2026, 1, 2), 10.0)])
    with Store(db) as s, caplog.at_level(logging.DEBUG):
        df = etf_prices_or_empty(["GDX", "URA"], store=s, absent_expected=True)
    assert set(df["ticker"]) == {"GDX"}
    assert any("URA" in r.getMessage() for r in caplog.records)  # 없는 것은 센다 (§2)


def test_sharadar_store_still_reads_etfs_from_bulk(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """`store_meta` 가 없는 스토어는 예전처럼 벌크를 본다 — 스토어 prices 에 GDX 가 있어도."""
    db = _store(tmp_path / "s.duckdb", None, [("GDX", date(2026, 1, 2), 10.0)])
    with Store(db) as s, caplog.at_level(logging.WARNING):
        df = etf_prices_or_empty(["GDX"], store=s, raw_dir=tmp_path / "nowhere")
    assert df.empty
    assert any("ETF 벌크를 읽지 못했다" in r.getMessage() for r in caplog.records)
