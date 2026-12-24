"""`msa demo` — 합성 스토어로 실제 일일 파이프라인을 돌린다 (키·네트워크·실제 스토어 없음).

합성 스토어는 `msa.data.schema` 의 스키마 그대로 만든다. 그래서 데모는 `msa run daily` 와 같은
코드(스캔 → 상위 K → 테마별 명단·하드 제외 → 트리아지 → 다이제스트)를 탄다 — 데모용 우회 경로가
없다. L3 판별(LLM)과 증거 실사(네트워크)만 끈다. 다이제스트에는 "판별 안 함" 이 그대로
적힌다.

**데이터는 전부 가짜다.** 테마는 이야기 여섯 개(잊힌 원자재 · 과열 성장 · 재고 순환 ·
구조적 쇠퇴 · 금리 민감 · 설비 투자)를 따라 만든 경로이고, 종목 티커는 숫자가 섞여 실제 미국
보통주와 겹치지 않는다 (`SY00`…). 테마마다 두 종목은 하드 제외 예시다 — `…0` 은 부채
과다(순부채/EBITDA), `…1` 은 현금 런웨이 부족. 이 값들은 형식을 보여 주려는 것이지 어떤 주장도
아니다.

시드와 기간이 고정이라 같은 입력이면 같은 스토어가 나온다.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from msa.config import ENV_DUCKDB, ENV_FRED_API_KEY, ENV_SHARADAR_RAW, ENV_STATE
from msa.errors import RefusedInput

DEMO_START = date(2008, 1, 2)
DEMO_END = date(2026, 6, 30)
_SEED = 20261206
_PER_THEME = 8

BANNER = (
    "> **합성 데모** — 스토어·테마·종목·재무가 전부 `msa demo` 가 만든 가짜입니다. "
    "실제 시장과 무관하며 투자 판단에 쓰지 마세요."
)

#: t(년, 0 = DEMO_START) → 테마 공통 로그 수준. 값은 이야기를 그리기 위한 손 선택이다.
Path_ = Callable[[np.ndarray], np.ndarray]


@dataclass(frozen=True)
class Story:
    """합성 테마 하나의 이야기 — 테마 정의와 공통 로그 수준 경로.

    Attributes:
        id: 테마 id (`themes.yaml` 의 `id`).
        name_ko: 테마 한국어 이름.
        cycle_class: 사이클 분류 (`docs/01`).
        level: 경과 연수 배열 → 테마 공통 로그 수준 배열.
    """

    id: str
    name_ko: str
    cycle_class: str
    level: Path_


STORIES: tuple[Story, ...] = (
    Story(
        "synth_forgotten",
        "합성 · 잊힌 원자재",
        "commodity_supply",
        lambda t: np.interp(t, [0, 6, 8, 16, 18.5], [0.0, 0.8, -0.9, -1.0, -0.8]),
    ),
    Story("synth_hot", "합성 · 과열 성장", "secular_growth", lambda t: 0.12 * t),
    Story(
        "synth_cyclical",
        "합성 · 재고 순환",
        "inventory",
        lambda t: 0.35 * np.sin(t * 2 * np.pi / 6),
    ),
    Story("synth_decline", "합성 · 구조적 쇠퇴", "secular_risk", lambda t: -0.07 * t),
    Story("synth_rate", "합성 · 금리 민감", "credit_rate", lambda t: 0.02 * t),
    Story(
        "synth_capex",
        "합성 · 설비 투자",
        "capex_program",
        lambda t: 0.05 * t + 0.2 * np.sin(t),
    ),
)


def _theme_record(i: int, s: Story) -> dict[str, Any]:
    """합성 테마 하나의 `themes.yaml` 레코드를 만든다.

    Args:
        i: 테마 순번 — 합성 산업 이름(`Synthetic Industry {i}`)에 쓴다.
        s: 테마 이야기.

    Returns:
        `themes.yaml` 의 테마 항목 dict.
    """
    return {
        "id": s.id,
        "name_ko": s.name_ko,
        "parent_sector": "Synthetic",
        "cycle_class": s.cycle_class,
        "industry_match": [f"Synthetic Industry {i}"],
        "include_tickers": [],
        "exclude_tickers": [],
        "etf_proxy": None,
        "etf_proxy_alt": [],
        "physical_ref": None,
        "correlation_cluster": None,
        "min_constituents": 5,
    }


def _quarter_row(
    tk: str, q: pd.Timestamp, lvl: float, up: bool, j: int, shares: float
) -> dict[str, Any]:
    """합성 종목의 분기(ARQ) 재무 행 하나를 만든다.

    `datekey` 는 분기말 40일 뒤다 (PIT 공시일 흉내). `j == 0` 은 부채 과다,
    `j == 1` 은 현금 부족·영업 적자로 만들어 하드 제외 예시가 되게 한다.

    Args:
        tk: 티커.
        q: 분기말 날짜 (`calendardate`).
        lvl: 테마 수준 배수 (`exp(로그 수준)`) — 매출에 곱한다.
        up: 확장기면 True — capex 가 D&A 보다 크다.
        j: 테마 안 종목 순번.
        shares: 주식 수.

    Returns:
        `fundamentals` 스키마 열 이름을 키로 하는 dict (값 단위는 달러).
    """
    rev = 100e6 * (1 + 0.3 * j) * lvl
    dep = 8e6 * (1 + 0.3 * j)
    capex = dep * (1.6 if up else 0.6)  # 확장기엔 capex > D&A, 침체기엔 < D&A
    debt = rev * (12.0 if j == 0 else 0.8)  # …0: 부채 과다
    cash = rev * (0.05 if j == 1 else 0.5)  # …1: 현금 부족
    opinc = rev * (-0.18 if j == 1 else 0.12)  # …1: 영업 적자
    return {
        "ticker": tk,
        "calendardate": q.date(),
        "datekey": (q + pd.Timedelta(days=40)).date(),  # 공시는 분기말 40일 뒤 (PIT)
        "dimension": "ARQ",
        "assets": rev * 4,
        "assetsavg": None,
        "assetsc": rev,
        "assetsnc": rev * 3,
        "capex": -capex,
        "cashneq": cash,
        "cor": rev * 0.6,
        "debt": debt,
        "debtc": debt * 0.2,
        "debtnc": debt * 0.8,
        "depamor": dep,
        "dps": 0.0,
        "ebit": opinc,
        "ebitda": opinc + dep,
        "epsdil": opinc * 0.7 / shares,
        "equity": rev * 2,
        "equityavg": None,
        "fcf": opinc + dep - capex,
        "gp": rev * 0.4,
        "intangibles": 0.0,
        "intexp": debt * 0.01,
        "invcap": rev * 3,
        "invcapavg": None,
        "inventory": rev * 0.3,
        "liabilities": rev * 2,
        "liabilitiesc": rev * 0.5,
        "ncfcommon": 0.0,
        "ncfdebt": 0.0,
        "ncfdiv": 0.0,
        "ncfo": opinc + dep,
        "netinc": opinc * 0.7,
        "opex": rev * 0.28,
        "opinc": opinc,
        "receivables": rev * 0.2,
        "retearn": rev,
        "revenue": rev,
        "rnd": 0.0,
        "sbcomp": 0.0,
        "sgna": rev * 0.2,
        "sharesbas": shares,
        "shareswadil": shares,
        "tangibles": rev * 4,
        "taxexp": opinc * 0.2,
        "workingcapital": rev * 0.5,
    }


def _frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[dict[str, Any]]]:
    """고정 시드로 합성 스토어의 표 세 개와 테마 레코드를 만든다.

    테마마다 `_PER_THEME` 종목을 영업일 격자(`DEMO_START`~`DEMO_END`)로 만들고, 시장 기준
    `SPY` 를 덧붙인다.

    Returns:
        `(tickers, prices, fundamentals, themes)` — 테마는 `themes.yaml` 레코드 목록.
    """
    rng = np.random.default_rng(_SEED)
    days = pd.bdate_range(DEMO_START, DEMO_END)
    t = np.arange(len(days)) / 252.0
    quarters = pd.date_range(DEMO_START, pd.Timestamp(DEMO_END) - pd.Timedelta(days=45), freq="QE")
    tq = np.array([(q - days[0]).days / 365.25 for q in quarters])

    tickers: list[dict[str, Any]] = []
    prices: list[pd.DataFrame] = []
    fund: list[dict[str, Any]] = []
    themes: list[dict[str, Any]] = []
    for i, s in enumerate(STORIES):
        themes.append(_theme_record(i, s))
        base = s.level(t)
        qlvl = s.level(tq)
        for j in range(_PER_THEME):
            tk = f"SY{i}{j}"
            shares = 50e6 * (1 + j)
            close = np.exp(np.log(20 + 5 * j) + base + np.cumsum(rng.normal(0, 0.015, len(t))))
            volume = rng.lognormal(13, 0.4, len(t)) * np.exp(0.5 * base)
            mcap = close * shares
            tickers.append(
                {
                    "ticker": tk,
                    "category": "Domestic Common Stock",
                    "industry": f"Synthetic Industry {i}",
                    "is_delisted": "N",
                    "sector": "Synthetic",
                    "siccode": None,
                    "name": f"Synthetic {s.id} #{j}",
                }
            )
            prices.append(
                pd.DataFrame(
                    {
                        "ticker": tk,
                        "date": days.date,
                        "close": close,
                        "closeunadj": close,
                        "dividends": 0.0,
                        "ev": mcap * 1.2,
                        "high": close * 1.01,
                        "low": close * 0.99,
                        "mcap": mcap,
                        "open": close,
                        "short_interest": np.nan,
                        "volume": volume,
                    }
                )
            )
            fund += [
                _quarter_row(tk, q, float(np.exp(lv)), lv > 0, j, shares)
                for q, lv in zip(quarters, qlvl, strict=True)
            ]

    # 시장 기준 — RS·상대거래대금의 분모 (l1.panel 은 prices 의 SPY 를 먼저 본다)
    spy = np.exp(np.log(100) + 0.07 * t + np.cumsum(rng.normal(0, 0.01, len(t))))
    prices.append(
        pd.DataFrame(
            {
                "ticker": "SPY",
                "date": days.date,
                "close": spy,
                "closeunadj": spy,
                "dividends": 0.0,
                "ev": np.nan,
                "high": spy,
                "low": spy,
                "mcap": np.nan,
                "open": spy,
                "short_interest": np.nan,
                "volume": 1e8,
            }
        )
    )
    tickers.append({"ticker": "SPY", "category": "ETF", "name": "Synthetic market"})
    return pd.DataFrame(tickers), pd.concat(prices, ignore_index=True), pd.DataFrame(fund), themes


def _refuse_foreign(db: Path, themes: Path) -> None:
    """데모가 만든 것이 아닌 스토어·테마 파일이 있으면 거부한다 — 둘 다 지우고 다시 쓰는 파일이다.

    Args:
        db: 덮어쓸 스토어 경로.
        themes: 덮어쓸 테마 파일 경로.

    Raises:
        RefusedInput: 앞선 데모의 산출물이라고 확인되지 않을 때.
    """
    import duckdb

    from msa.data.schema import STORE_META_TABLE

    if not db.exists() and not themes.exists():
        return
    source = None
    if db.exists():
        try:
            with duckdb.connect(str(db), read_only=True) as con:
                row = con.execute(
                    f"select value from {STORE_META_TABLE} where key = 'source'"
                ).fetchone()
            source = row[0] if row else None
        except duckdb.Error:
            source = None
    if source != "synthetic":
        raise RefusedInput(
            f"{db.parent} 에 데모가 만들지 않은 store.duckdb 나 state/themes.yaml 이 있다 — "
            "덮어쓰지 않는다. 빈 디렉터리를 --out 으로 준다"
        )


def build_store(root: Path) -> tuple[Path, Path]:
    """`root/store.duckdb` 와 `root/state/themes.yaml` 을 만든다 → (스토어, state 디렉터리).

    기존 `store.duckdb` 는 지우고 새로 만든다. 메타 표에는 `source=synthetic` 을 적는다.

    Args:
        root: 데모 작업 디렉터리. 없으면 만든다.

    Returns:
        `(스토어 경로, state 디렉터리)`.
    """
    import duckdb

    from msa.data.schema import STORE_META_TABLE, STORE_SCHEMA, create_tables

    root.mkdir(parents=True, exist_ok=True)
    db = root / "store.duckdb"
    _refuse_foreign(db, root / "state" / "themes.yaml")
    db.unlink(missing_ok=True)
    tickers, prices, fund, themes = _frames()
    con = duckdb.connect(str(db))
    try:
        create_tables(con, with_meta=True)
        # 출처를 먼저 적는다 — 만들다 끊겨도 다음 실행이 데모의 것임을 알아보고 다시 만든다
        con.executemany(
            f"insert into {STORE_META_TABLE} values (?, ?)",
            [("source", "synthetic"), ("min_tickers", str(len(tickers)))],
        )
        for table, frame in (("tickers", tickers), ("prices", prices), ("fundamentals", fund)):
            cols = [c for c, _ in STORE_SCHEMA[table]]
            full = frame.reindex(columns=cols)
            con.register("_src", full)
            con.execute(f"insert into {table} select * from _src")
            con.unregister("_src")
    finally:
        con.close()
    state = root / "state"
    state.mkdir(exist_ok=True)
    (state / "themes.yaml").write_text(
        yaml.safe_dump(
            {"schema_version": 1, "defaults": {"min_constituents": 5}, "themes": themes},
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return db, state


#: 데모 동안 덮거나 지우는 환경변수. `FRED_API_KEY` 는 **지운다** — 스캔은 CPI 가 캐시에
#: 없으면 키로 FRED 를 부르는데, 데모는 네트워크를 쓰지 않는다고 약속한다
#: (CPI 는 data_missing 으로 남는다).
_ENV_KEYS = (ENV_DUCKDB, ENV_STATE, ENV_SHARADAR_RAW, ENV_FRED_API_KEY)


@contextmanager
def _pointed_at(db: Path, state: Path, raw: Path) -> Iterator[None]:
    """경로 환경변수를 데모 디렉터리로 돌리고 FRED 키를 숨긴다. 끝나면 사용자 값으로 되돌린다.

    Args:
        db: 합성 스토어 경로 (`MSA_DUCKDB`).
        state: 데모 산출물 루트 (`MSA_STATE`).
        raw: 벤더 벌크 경로 (`MSA_SHARADAR_RAW`) — 데모는 없는 경로를 넘긴다.

    Yields:
        환경변수를 바꾼 동안 한 번.
    """
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    os.environ.pop(ENV_FRED_API_KEY, None)
    os.environ.update({ENV_DUCKDB: str(db), ENV_STATE: str(state), ENV_SHARADAR_RAW: str(raw)})
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@dataclass(frozen=True)
class DemoResult:
    """데모 실행 결과.

    Attributes:
        digest_md: 합성 배너를 앞에 붙인 다이제스트 마크다운.
        digest_path: 다이제스트를 쓴 경로. 임시 디렉터리에서 돌았으면 None.
        exit_code: 일일 파이프라인 종료 코드.
    """

    digest_md: str
    digest_path: Path | None
    exit_code: int


def run(out: Path | None = None) -> DemoResult:
    """합성 스토어를 만들고 일일 파이프라인을 돌린다.

    `out` 이 없으면 임시 디렉터리에서 돌고 끝나면 지운다.

    Args:
        out: 산출물을 남길 디렉터리. None 이면 임시 디렉터리.

    Returns:
        데모 실행 결과. 임시 디렉터리에서 돌았으면 `digest_path` 는 None.
    """
    if out is None:
        with tempfile.TemporaryDirectory(prefix="msa-demo-") as tmp:
            res = _run_in(Path(tmp))
            return DemoResult(res.digest_md, None, res.exit_code)
    return _run_in(out)


def _run_in(root: Path) -> DemoResult:
    """`root` 아래에 합성 스토어를 만들고 환경변수를 돌려 `run_daily` 를 돈다.

    L3 판별·발신·README 갱신·증거 실사는 끈다. 다이제스트는 배너를 붙여 다시 쓴다.

    Args:
        root: 데모 작업 디렉터리.

    Returns:
        데모 실행 결과.
    """
    from msa.pipeline.daily import run_daily

    db, state = build_store(root)
    with _pointed_at(db, state, root / "no-bulk"):
        res = run_daily(
            asof=DEMO_END,
            write=True,
            send=False,
            audit=False,
            research=False,
            update_readme=False,
        )
    digest_md = f"{BANNER}\n\n{res.digest_md}"
    path = None
    if res.out_dir is not None:
        path = Path(res.out_dir) / "digest.md"
        path.write_text(digest_md, encoding="utf-8")
    return DemoResult(digest_md, path, res.exit_code)
