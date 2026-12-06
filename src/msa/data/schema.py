"""스토어 스키마 — 코드가 읽는 DuckDB 의 테이블·컬럼·타입을 한 곳에 선언한다.

값은 `~/data/us_micro.duckdb`(Sharadar 적재, 2026-12-06 실측)의 `information_schema` 를
그대로 옮긴 것이다. 계층 코드는 이 테이블 이름을 원시 SQL 로 직접 부른다
(`l1/panel.py`·`l4/features.py` 등). 그래서 Sharadar 가 아닌 스토어(합성 데모 · 무료 데이터
적재)가 같은 경로를 타려면 **이 스키마를 그대로** 만들어야 한다 — 새 인터페이스를 짜는 대신
스키마를 계약으로 둔다.

`test_store_contract.py` 의 `data` 마커 테스트가 실제 스토어와 이 선언을 대조한다. 실제 스토어가
바뀌면 그 테스트가 깨지고, 여기를 실측에 맞춰 고친다.

`store_meta` 는 Sharadar 스토어에 없는 **선택** 테이블이다. 스토어가 자기 출처와 규모를 선언한다:

| key | 뜻 |
|---|---|
| `source` | 적재 출처 (`synthetic` 등). 없으면 Sharadar 스토어로 본다 |
| `min_tickers` | `tickers` 의 최소 행수. 없으면 `store.TICKERS_META_MIN_ROWS` (Sharadar 기준) |
"""

from __future__ import annotations

from typing import Any

#: 테이블 → ((컬럼, DuckDB 타입), …) — ordinal 순서 그대로.
STORE_SCHEMA: dict[str, tuple[tuple[str, str], ...]] = {
    "actions": (
        ("ticker", "VARCHAR"),
        ("date", "DATE"),
        ("action", "VARCHAR"),
        ("value", "DOUBLE"),
        ("name", "VARCHAR"),
        ("contraticker", "VARCHAR"),
    ),
    "estimates": (
        ("ticker", "VARCHAR"),
        ("calendardate", "DATE"),
        ("datekey", "DATE"),
        ("eps_est_fwd", "DOUBLE"),
        ("eps_growth_fwd", "DOUBLE"),
    ),
    "fundamentals": (
        ("ticker", "VARCHAR"),
        ("calendardate", "DATE"),
        ("datekey", "DATE"),
        ("dimension", "VARCHAR"),
        *(
            (c, "DOUBLE")
            for c in [
                "assets",
                "assetsavg",
                "assetsc",
                "assetsnc",
                "capex",
                "cashneq",
                "cor",
                "debt",
                "debtc",
                "debtnc",
                "depamor",
                "dps",
                "ebit",
                "ebitda",
                "epsdil",
                "equity",
                "equityavg",
                "fcf",
                "gp",
                "intangibles",
                "intexp",
                "invcap",
                "invcapavg",
                "inventory",
                "liabilities",
                "liabilitiesc",
                "ncfcommon",
                "ncfdebt",
                "ncfdiv",
                "ncfo",
                "netinc",
                "opex",
                "opinc",
                "receivables",
                "retearn",
                "revenue",
                "rnd",
                "sbcomp",
                "sgna",
                "sharesbas",
                "shareswadil",
                "tangibles",
                "taxexp",
                "workingcapital",
            ]
        ),
    ),
    "insiders": (
        ("ticker", "VARCHAR"),
        ("calendardate", "DATE"),
        ("datekey", "DATE"),
        ("insider_net_shares", "DOUBLE"),
    ),
    "institutions": (
        ("ticker", "VARCHAR"),
        ("calendardate", "DATE"),
        ("datekey", "DATE"),
        ("inst_holders", "DOUBLE"),
        ("inst_shares", "DOUBLE"),
    ),
    "prices": (
        ("ticker", "VARCHAR"),
        ("date", "DATE"),
        *(
            (c, "DOUBLE")
            for c in [
                "close",
                "closeunadj",
                "dividends",
                "ev",
                "high",
                "low",
                "mcap",
                "open",
                "short_interest",
                "volume",
            ]
        ),
    ),
    "sp500": (
        ("date", "DATE"),
        ("action", "VARCHAR"),
        ("ticker", "VARCHAR"),
        ("name", "VARCHAR"),
        ("contraticker", "VARCHAR"),
    ),
    "tickers": tuple(
        (c, "VARCHAR")
        for c in [
            "ticker",
            "category",
            "industry",
            "is_delisted",
            "location",
            "permaticker",
            "relatedtickers",
            "secfilings",
            "sector",
            "siccode",
            "name",
        ]
    ),
}

#: 스토어 자기 선언 테이블 (선택). Sharadar 스토어에는 없다.
STORE_META_TABLE = "store_meta"


def create_tables(con: Any, *, with_meta: bool) -> None:
    """빈 테이블을 `STORE_SCHEMA` 그대로 만든다. `with_meta` 면 `store_meta` 도.

    Args:
        con: DuckDB 연결(`execute` 를 가진 객체). 테이블이 이미 있으면 DuckDB 오류가 그대로
            올라온다.
        with_meta: 참이면 `store_meta(key VARCHAR, value VARCHAR)` 테이블도 만든다.
    """
    for table, cols in STORE_SCHEMA.items():
        body = ", ".join(f'"{c}" {t}' for c, t in cols)
        con.execute(f"create table {table} ({body})")
    if with_meta:
        con.execute(f"create table {STORE_META_TABLE} (key VARCHAR, value VARCHAR)")
