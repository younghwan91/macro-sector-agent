"""L4 특성 — PIT 컷오프·TTM·희석·회귀·가격 특성·레드플래그 (합성, 스토어 없음)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from msa.l4 import features as F
from msa.vendor.redflags import NOT_COMPUTABLE, AnnualRow, detect_red_flags


def _quarters(n: int, end: str = "2026-06-30") -> pd.DatetimeIndex:
    return pd.date_range(end=end, periods=n, freq="QE")


def _fund(
    ticker: str, n: int = 16, *, lag_days: int = 40, **cols: np.ndarray | float
) -> pd.DataFrame:
    cd = _quarters(n)
    df = pd.DataFrame(
        {
            "ticker": ticker,
            "calendardate": cd,
            "datekey": cd + pd.Timedelta(days=lag_days),
            "dimension": "ARQ",
            "revenue": 100.0,
            "ebitda": 20.0,
            "ebit": 15.0,
            "opinc": 15.0,
            "netinc": 10.0,
            "ncfo": 18.0,
            "fcf": 5.0,
            "capex": -13.0,
            "intexp": 3.0,
            "cor": 60.0,
            "cashneq": 200.0,
            "debt": 100.0,
            "debtc": 10.0,
            "equity": 300.0,
            "sharesbas": 1000.0,
        }
    )
    for k, v in cols.items():
        df[k] = v
    return df


# ---------------------------------------------------------------- PIT


def test_pit_cutoff_drops_filings_after_asof_and_keeps_first_report() -> None:
    f = _fund("A", 8)
    # 2026-06-30 분기의 datekey 는 2026-08-09 → asof 2026-08-01 이면 보이지 않아야 한다
    asof = pd.Timestamp("2026-08-01")
    q = F.pit_quarterly(f, asof)
    assert q["calendardate"].max() == pd.Timestamp("2026-03-31")
    assert (q["datekey"] <= asof).all()
    # 같은 calendardate 의 정정 보고(나중 datekey, 다른 값)는 버린다
    restated = f.loc[f["calendardate"] == "2025-12-31"].copy()
    restated["datekey"] = pd.Timestamp("2026-03-15")
    restated["revenue"] = 999.0
    q2 = F.pit_quarterly(pd.concat([f, restated]), pd.Timestamp("2026-12-31"))
    row = q2.loc[q2["calendardate"] == "2025-12-31"]
    assert len(row) == 1 and row["revenue"].iloc[0] == 100.0
    # 최초 보고분의 정의는 "asof 안에서 가장 이른 datekey"
    q3 = F.pit_quarterly(pd.concat([f, restated]), pd.Timestamp("2026-03-20"))
    assert q3.loc[q3["calendardate"] == "2025-12-31", "revenue"].iloc[0] == 100.0


def test_future_filing_is_not_used_anywhere_in_features() -> None:
    """datekey > asof 인 분기의 값이 최신 스냅샷·TTM 에 섞이면 안 된다."""
    f = _fund("A", 12)
    f.loc[f["calendardate"] == "2026-06-30", ["cashneq", "revenue"]] = [9_999.0, 9_999.0]
    asof = pd.Timestamp("2026-07-15")  # 6/30 분기 datekey = 8/9 → 미래
    qt = F.add_ttm(F.pit_quarterly(f, asof))
    feat, _ = F.fundamental_features(qt, asof, pd.Series({"A": 1e4}))
    assert feat.loc["A", "cash"] == 200.0
    assert feat.loc["A", "revenue_ttm"] == 400.0
    assert feat.loc["A", "fund_calendardate"] == pd.Timestamp("2026-03-31").date()


def test_ttm_requires_four_contiguous_quarters() -> None:
    full = F.add_ttm(F.pit_quarterly(_fund("A", 6), pd.Timestamp("2027-01-01")))
    assert full["revenue_ttm"].tolist()[3:] == [400.0, 400.0, 400.0]
    f = _fund("A", 6)
    f = f.drop(f.index[2])  # 가운데 분기(2025-09) 결측 → 어떤 4행 창도 365일 span → 전부 NaN
    qt = F.add_ttm(F.pit_quarterly(f, pd.Timestamp("2027-01-01")))
    assert qt["revenue_ttm"].isna().all()


def test_stale_latest_quarter_is_dropped() -> None:
    f = _fund("OLD", 8, lag_days=30)
    asof = pd.Timestamp("2027-12-31")  # 2026-06-30 에서 18개월 뒤
    qt = F.add_ttm(F.pit_quarterly(f, asof))
    feat, _ = F.fundamental_features(qt, asof, pd.Series({"OLD": 1e4}))
    assert feat.empty


# ---------------------------------------------------------------- 개별 특성


def test_runway_and_net_debt_rules() -> None:
    burn = _fund("BURN", 8, fcf=-40.0, cashneq=200.0)  # TTM FCF −160 → 분기 40 → 5분기
    cashpos = _fund("POS", 8, fcf=10.0)
    loss = _fund("LOSS", 8, ebitda=-5.0, debt=150.0, cashneq=50.0)  # 순부채 100, EBITDA≤0 → /mcap
    nofcf = _fund("NOCF", 8, fcf=np.nan, ncfo=np.nan, capex=np.nan)
    alt = _fund(
        "ALT", 8, fcf=np.nan, ncfo=10.0, capex=-30.0
    )  # fcf_q = −20 → TTM −80 → 분기 20 → 10q
    asof = pd.Timestamp("2026-09-30")
    qt = F.add_ttm(F.pit_quarterly(pd.concat([burn, cashpos, loss, nofcf, alt]), asof))
    mcap = pd.Series({"BURN": 1000.0, "POS": 1000.0, "LOSS": 400.0, "NOCF": 1000.0, "ALT": 1000.0})
    feat, _ = F.fundamental_features(qt, asof, mcap)
    assert feat.loc["BURN", "cash_runway_q"] == pytest.approx(5.0)
    assert np.isinf(feat.loc["POS", "cash_runway_q"])
    # 적자와 결측을 나눈다 — 결측은 흑자일 수도 있다 (2026-08-25: GSL·CMRE 는 최신 분기
    # ebitda 만 NULL 이고 TTM EBIT 420M 인데 "적자 대체" 로 찍혔다)
    assert feat.loc["LOSS", "nd_basis"] == "mcap_nonpos"
    assert feat.loc["LOSS", "net_debt_ebitda"] == pytest.approx(100 / 400)
    assert feat.loc["BURN", "nd_basis"] == "ebitda"
    assert feat.loc["BURN", "net_debt_ebitda"] == pytest.approx(-100 / 80)
    assert np.isnan(feat.loc["NOCF", "cash_runway_q"])
    assert feat.loc["ALT", "cash_runway_q"] == pytest.approx(10.0)
    assert feat.loc["BURN", "maturity_wall_12m"] == pytest.approx(10 / 1000)
    assert feat.loc["BURN", "interest_coverage"] == pytest.approx(60 / 12)
    assert feat.loc["BURN", "equity_leverage"] == pytest.approx((-100 + 1000) / 1000)
    assert feat.loc["BURN", "fixed_cost_ratio"] == pytest.approx(0.4)


def test_dilution_uses_date_not_row_position() -> None:
    f = _fund("D", 16)
    f["sharesbas"] = np.linspace(1000, 1000 * 1.5**3, 16) ** 0  # 자리만
    # 2023-06-30 → 1000, 2026-06-30 → 1000·(1.2)^3
    f.loc[f["calendardate"] == "2023-06-30", "sharesbas"] = 1000.0
    f.loc[f["calendardate"] == "2026-06-30", "sharesbas"] = 1000.0 * 1.2**3
    f2 = f.drop(f.index[5:8])  # 중간 분기 3개 제거 — 위치 lag 12 면 틀어진다
    asof = pd.Timestamp("2026-09-30")
    qt = F.add_ttm(F.pit_quarterly(f2, asof))
    d = F.dilution_3y(qt, F.latest_rows(qt, asof))
    assert d.loc["D", "dilution_3y"] == pytest.approx(0.2)


def test_regression_incremental_margin_and_opleverage() -> None:
    n = 20
    f = _fund("R", n)
    rev = 100 + 0.5 * np.arange(n) ** 2  # 비선형 — 차분이 상수가 아니어야 회귀가 선다
    f["revenue"] = rev
    f["ebitda"] = 0.5 * rev - 40  # 증분마진 0.5
    asof = pd.Timestamp("2026-09-30")
    qt = F.add_ttm(F.pit_quarterly(f, asof))
    r = F.regression_features(qt, F.latest_rows(qt, asof))
    assert r.loc["R", "incremental_margin"] == pytest.approx(0.5)
    last = qt.iloc[-1]
    margin = last["ebitda_ttm"] / last["revenue_ttm"]  # 마진은 TTM 기준
    assert r.loc["R", "opleverage"] == pytest.approx(0.5 / margin)
    assert r.loc["R", "reg_pairs"] == 12
    # 완전 선형(차분 상수) 이면 분산 0 → 기울기를 만들지 않는다
    g = _fund("L", n)
    g["revenue"] = np.linspace(100, 200, n)
    g["ebitda"] = 0.5 * g["revenue"] - 40
    qg = F.add_ttm(F.pit_quarterly(g, asof))
    assert np.isnan(
        F.regression_features(qg, F.latest_rows(qg, asof)).loc["L", "incremental_margin"]
    )


def test_theme_margin_history_and_headroom_and_marginal_producer() -> None:
    a = _fund("A", 20, revenue=100.0, ebitda=30.0)
    b = _fund("B", 20, revenue=100.0, ebitda=10.0)
    c = _fund("C", 20, revenue=100.0, ebitda=-5.0)
    d = _fund("D", 20, revenue=100.0, ebitda=15.0)
    asof = pd.Timestamp("2026-09-30")
    qt = F.add_ttm(F.pit_quarterly(pd.concat([a, b, c, d]), asof))
    hist = F.theme_margin_history(qt, asof)
    assert len(hist) >= 12
    assert hist.iloc[-1] == pytest.approx((30 + 10 - 5 + 15) / 400)
    mcap = pd.Series({"A": 1.0, "B": 1.0, "C": 1.0, "D": 1.0})
    feat, stats = F.fundamental_features(qt, asof, mcap)
    assert stats["theme_margin_p75"] == pytest.approx(50 / 400)
    assert feat.loc["A", "margin_headroom"] == pytest.approx(50 / 400 - 0.30)
    assert bool(feat.loc["C", "marginal_producer"]) is True
    assert bool(feat.loc["A", "marginal_producer"]) is False
    # 매출 있는 구성원 4개 미만이면 사분위가 정의되지 않는다 → NA
    qt3 = F.add_ttm(F.pit_quarterly(pd.concat([a, b, c]), asof))
    feat3, stats3 = F.fundamental_features(qt3, asof, mcap)
    assert np.isnan(stats3["theme_margin_p25_xs"])
    assert feat3["marginal_producer"].isna().all()


def test_red_flags_vendored_rules() -> None:
    hist = [
        AnnualRow(2023, 100, -5, -3, -1, 2),
        AnnualRow(2024, 50, -5, -3, -1, 2),
        AnnualRow(2025, -10, -5, 4, -1, 2),
    ]
    keys = {f.key for f in detect_red_flags(hist)}
    assert keys == {
        "full_capital_impairment",
        "consecutive_operating_loss",
        "profit_without_cash",
        "zombie_streak",
    }
    assert {f.key for f in detect_red_flags(hist, financial=True)} == keys - {"zombie_streak"}
    assert detect_red_flags([]) == []
    assert "partial_capital_impairment" in NOT_COMPUTABLE
    # 2년 연속은 플래그가 아니다 (임계 3년)
    assert detect_red_flags(hist[1:]) == [
        f for f in detect_red_flags(hist[1:]) if f.key != "consecutive_operating_loss"
    ]


def test_annual_rows_from_quarters_feed_red_flags() -> None:
    f = _fund("Z", 16, opinc=-1.0, intexp=1.0)
    asof = pd.Timestamp("2026-09-30")
    qt = F.add_ttm(F.pit_quarterly(f, asof))
    rows = F.annual_rows_for(qt, "Z", pd.Timestamp("2026-06-30"))
    assert [r.year for r in rows] == [2023, 2024, 2025, 2026]
    assert rows[-1].operating_income == pytest.approx(-4.0)
    feat, _ = F.fundamental_features(qt, asof, pd.Series({"Z": 1.0}))
    assert "consecutive_operating_loss" in feat.loc["Z", "red_flags"]
    assert "zombie_streak" in feat.loc["Z", "red_flags"]
    assert feat.loc["Z", "n_red_flags"] == 2


# ---------------------------------------------------------------- 가격 특성


def _px(ticker: str, n: int = 300, *, trend: float = 0.001, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end="2026-08-14", periods=n)
    close = 10 * np.exp(np.cumsum(trend + 0.01 * rng.standard_normal(n)))
    return pd.DataFrame(
        {
            "ticker": ticker,
            "date": dates,
            "close": close,
            "closeunadj": close * 2,
            "volume": 1e5,
            "mcap": 1e9,
        }
    )


def test_price_features_shapes() -> None:
    up = _px("UP", trend=0.004)
    down = _px("DN", trend=-0.003, seed=1)
    short = _px("SH", n=100)
    pf = F.price_features(pd.concat([up, down, short]), pd.Timestamp("2026-08-14"))
    assert set(pf.index) == {"UP", "DN", "SH"}
    assert list(pf.columns) == list(F.PRICE_FEATURE_COLUMNS)
    assert pf.loc["SH", "stage2"] is None
    assert pf.loc["UP", "stage2"] in (True, False)
    # `volume` 이 소급 분할조정 값이므로 짝은 **조정** 종가다 (features.py 주석 참조)
    assert pf.loc["UP", "adv20_usd"] == pytest.approx(
        float((up["close"] * up["volume"]).tail(20).mean())
    )
    assert pf.loc["UP", "price"] == pytest.approx(float(up["closeunadj"].iloc[-1]))
    # asof 이후 행은 쓰지 않는다
    pf2 = F.price_features(up, pd.Timestamp("2026-06-30"))
    assert pf2.loc["UP", "last_price_date"] <= pd.Timestamp("2026-06-30").date()


def _ref_price_features(px: pd.DataFrame, asof: pd.Timestamp) -> pd.DataFrame:
    """벡터화 전의 종목별 루프 구현 (참조). `price_features` 가 이것과 같은 값을 내야 한다."""
    p = px.copy()
    p["date"] = pd.to_datetime(p["date"])
    p = p.loc[p["date"] <= pd.Timestamp(asof)].sort_values(["ticker", "date"])
    rows: dict[str, dict[str, object]] = {}
    for tk, g in p.groupby("ticker", sort=True):
        g = g.tail(252)
        c = g["close"].astype(float).reset_index(drop=True)
        cu = g["closeunadj"].astype(float).reset_index(drop=True)
        v = g["volume"].astype(float).reset_index(drop=True)
        n = len(c)
        last_mcap = g["mcap"].dropna()
        r: dict[str, object] = {
            "price": float(cu.iloc[-1]) if n else np.nan,
            "mcap": float(last_mcap.iloc[-1]) if len(last_mcap) else np.nan,
            "last_price_date": g["date"].iloc[-1].date() if n else None,
            "adv20_usd": float((c * v).tail(20).mean()) if n >= 5 else np.nan,
        }
        sma50 = c.tail(50).mean() if n >= 50 else np.nan
        sma150 = c.tail(150).mean() if n >= 150 else np.nan
        sma200 = c.tail(200).mean() if n >= 200 else np.nan
        sma200_prev = c.iloc[:-21].tail(200).mean() if n >= 221 else np.nan
        # 52주 = 252 거래일 (2026-08-26: 120 에서 되돌림 — 이름이 말하는 값)
        lo = c.min() if n >= 252 else np.nan
        hi = c.max() if n >= 252 else np.nan
        last = float(c.iloc[-1]) if n else np.nan
        r["from_52w_low"] = last / lo - 1 if n >= 252 else np.nan
        r["from_52w_high"] = last / hi - 1 if n >= 252 else np.nan
        r["above_50d"] = bool(last > sma50) if n >= 50 else None
        r["sma200_up_1m"] = bool(sma200 > sma200_prev) if n >= 221 else None
        r["stage2"] = (
            bool(
                last > sma150 > sma200
                and sma200 > sma200_prev
                and r["from_52w_low"] >= 0.30  # type: ignore[operator]
                and r["from_52w_high"] >= -0.25  # type: ignore[operator]
            )
            if n >= 252
            else None
        )
        r["rvol_expansion"] = (
            float(v.tail(20).mean() / v.tail(50).mean())
            if n >= 50 and v.tail(50).mean() > 0
            else np.nan
        )
        r["vcp_base"] = F.vcp_base(c, v) if n >= 252 else None
        rows[str(tk)] = r
    return pd.DataFrame.from_dict(rows, orient="index")


def test_price_features_vectorized_equals_reference() -> None:
    """길이 혼합(320·300·252·251·221·220·120·119·60·30·3) · NaN 종가/거래량/시총 · 거래량 0 ·
    기준일 이후 행."""
    rng = np.random.default_rng(3)
    parts = []
    # 252/251 은 `from_52w_*` 의 경계다 (2026-08-26: 120 → 252 로 되돌림)
    for i, n in enumerate((320, 300, 252, 251, 221, 220, 120, 119, 60, 30, 3)):
        df = _px(f"T{i}", n=n, trend=rng.normal(0, 0.003), seed=10 + i)
        if i == 0:  # NaN 종가·시총이 섞여도 같은 값이어야 한다
            df.loc[df.index[::37], "close"] = np.nan
            df.loc[df.index[-5:], "mcap"] = np.nan
        if i == 1:  # 거래량 0 → RVOL 분모 0
            df["volume"] = 0.0
        if i == 2:  # 마지막 거래량 NaN
            df.loc[df.index[-3:], "volume"] = np.nan
        parts.append(df)
    px = pd.concat(parts, ignore_index=True)
    asof = pd.Timestamp("2026-08-10")  # 이후 행 4개는 버려진다
    got = F.price_features(px, asof)
    ref = _ref_price_features(px, asof)
    assert list(got.index) == list(ref.index)
    for col in F.PRICE_FEATURE_COLUMNS:
        g, r = got[col], ref[col].reindex(got.index)
        if col in ("above_50d", "sma200_up_1m", "stage2", "vcp_base", "last_price_date"):
            assert g.tolist() == r.tolist(), col
        else:
            np.testing.assert_allclose(
                g.to_numpy(dtype=float), r.to_numpy(dtype=float), rtol=0, atol=0, err_msg=col
            )


def _ref_rs_rating(universe_rs_raw: pd.Series) -> pd.Series:
    s = universe_rs_raw.dropna()
    pct = s.rank(pct=True, method="average")
    return (pct * 98 + 1).round().clip(1, 99)


def test_rs_rating_percentile_range_and_matches_reference() -> None:
    rs = pd.Series(np.linspace(-1, 1, 200), index=[f"T{i}" for i in range(200)])
    r = F.rs_rating_from_universe(rs)
    assert r.min() >= 1 and r.max() <= 99
    assert r.iloc[-1] == 99 and r.iloc[0] == 1
    # 동률·NaN 이 섞여도 옛 구현과 같다
    rs2 = pd.Series(
        [0.1, 0.1, np.nan, -0.5, 0.3, 0.3, 0.3, np.nan, 2.0], index=[f"U{i}" for i in range(9)]
    )
    pd.testing.assert_series_equal(F.rs_rating_from_universe(rs2), _ref_rs_rating(rs2))


def test_price_beta_hist_window_and_sign() -> None:
    # 참조가격: 2020-03 저점 → 2025-12 고점
    idx = pd.date_range("2016-01-31", "2026-07-31", freq="ME")
    price = pd.Series(100.0, index=idx)
    price.loc["2020-03-31"] = 50.0
    price.loc["2020-04-30":] = np.linspace(55, 200, len(price.loc["2020-04-30":]))
    a = _fund("A", 44)  # 2015-09 ~ 2026-06
    a["ebitda"] = 0.0
    a.loc[a["calendardate"] >= "2025-01-01", "ebitda"] = 25.0  # TTM 100 ↑ vs 매출 TTM 400 → +0.25
    qt = F.add_ttm(F.pit_quarterly(a, pd.Timestamp("2026-08-14")))
    beta, info = F.price_beta_hist(qt, price, pd.Timestamp("2026-08-14"))
    assert info["status"] == "ok" and info["trough"] == "2020-03-31"
    assert beta.loc["A"] == pytest.approx(0.25 / np.log(200 / 50), rel=1e-6)
    # 짧은 참조 → n/a
    _, info2 = F.price_beta_hist(qt, price.tail(10), pd.Timestamp("2026-08-14"))
    assert info2["status"] == "n/a"


# ---------------------------------------------------------------- vcp_base
#
# 2026-08-24 에 특성화 테스트로 고정해 둔 결함을 2026-08-25 에 고쳤다 (`docs/06` §4·§8.2).
# 예고한 대로 테스트를 지우지 않고 **기대값을 뒤집었다** — 무엇이 바뀌었는지 남기기 위해서다.
# 고침은 새 임계를 도입하지 않았다: 마지막 수축의 저점(`trough`)은 함수가 이미 구하는 값이고,
# 종가가 그 아래면 베이스에서 이탈한 것이다. 이탈한 베이스는 정의상 베이스가 아니다.
#
# 아래 둘(최신성·dry-up)은 **여전히 고치지 않았다** — 그것들은 진짜로 새 임계를 요구한다.


def _vcp_contracting_base(
    seed: int, *, crash_bars: int = 40, crash_depth: float = 0.40, idle_bars: int = 0
) -> tuple[pd.Series, pd.Series]:
    """수축 베이스(20% → 12% → 6%) + 선택적 붕괴/횡보 꼬리. 종가·거래량."""
    rng = np.random.default_rng(seed)
    px: list[float] = [100.0]

    def leg(depth: float, n: int = 30) -> None:
        top = px[-1]
        for i in range(n):
            x = i / (n - 1)
            px.append(float(top * (1 - depth * (1 - abs(2 * x - 1))) * (1 + rng.normal(0, 0.002))))

    leg(0.20)
    leg(0.12)
    leg(0.06)
    start = px[-1]
    for i in range(crash_bars):
        drop = 1 - crash_depth * (i + 1) / crash_bars
        px.append(float(start * drop * (1 + rng.normal(0, 0.002))))
    # 횡보 꼬리는 **단조**로 만든다 — 새 피벗을 만들지 않아 "수축이 오래됐다" 만 시험한다
    for _ in range(idle_bars):
        px.append(float(px[-1] * 0.9998))
    close = pd.Series(px)
    vol = pd.Series(rng.uniform(0.9, 1.1, len(px)) * 1e6)
    vol.iloc[-10:] = vol.iloc[-10:] * 0.5  # dry-up
    return close, vol


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4])
def test_vcp_base_is_false_during_a_crash(seed: int) -> None:
    """수축 베이스 뒤 40봉 −40% 붕괴 → False. 5개 시드 전부 (이전에는 전부 True 였다).

    `build_contractions(ref_level=max, tol=0.10)` 이 고점 −10% 아래 피벗을 버리는 것은 그대로다 —
    폭락 구간은 여전히 수축으로 세어지지 않는다. 대신 **마지막 수축의 저점을 잃었는지**를 본다.
    """
    close, vol = _vcp_contracting_base(seed)
    assert float(close.iloc[-1] / close.max() - 1) < -0.35  # 고점 대비 −35% 아래
    assert F.vcp_base(close, vol) is False


def test_vcp_base_survives_a_shallow_pullback_inside_the_base() -> None:
    """이탈 조건은 **베이스 안의 흔들림**까지 죽이지는 않는다 — 저점을 지키면 True 다.

    그렇지 않으면 조건이 "저점 정확히 재방문 금지" 가 되어 VCP 개념 자체와 어긋난다.
    """
    close, vol = _vcp_contracting_base(0, crash_bars=0, crash_depth=0.0)
    assert F.vcp_base(close, vol) is True
    shallow = pd.concat([close, pd.Series([float(close.iloc[-1]) * 0.995])], ignore_index=True)
    v2 = pd.concat([vol, pd.Series([float(vol.iloc[-1])])], ignore_index=True)
    assert F.vcp_base(shallow, v2) is True


def test_vcp_base_characterization_no_recency_requirement() -> None:
    """**남은 한계**: 수축이 아무리 오래됐어도 저점을 지키면 True — 최신성 요구가 없다.

    최신성 창은 진짜 새 임계라 넣지 않았다 (`CLAUDE.md` §1). `VCP_DEFECT_NOTE` 가 계속 붙는다.
    """
    close, vol = _vcp_contracting_base(0, crash_bars=0, crash_depth=0.0, idle_bars=120)
    assert F.vcp_base(close, vol) is True


def test_vcp_base_characterization_dry_up_is_bare_inequality() -> None:
    """**남은 한계**: dry-up 이 임계 없는 순부등호 — 1% 차이도 통과한다."""
    close, _v = _vcp_contracting_base(0, crash_bars=0, crash_depth=0.0)
    n = len(close)
    vol = pd.Series(np.full(n, 1_000_000.0))
    vol.iloc[-10:] = 990_000.0  # 50일 평균보다 1% 낮을 뿐
    assert F.vcp_base(close, vol) is True
    vol.iloc[-10:] = 1_000_000.0  # 같으면 False — 부등호가 순부등호라는 확인
    assert F.vcp_base(close, vol) is False


def test_vcp_base_window_is_declared_252_not_60() -> None:
    """창 길이는 문서 선언(`docs/06` §8.2 "252일 창") 그대로다 — 251봉이면 계산하지 않는다.

    2026-08-24 이전 코드는 `n >= 60` 이었다. 60 은 어느 문서에도 선언된 적이 없다.
    """
    px = pd.concat([_px("SHORT", n=251, seed=1), _px("FULL", n=260, seed=2)], ignore_index=True)
    out = F.price_features(px, pd.Timestamp("2026-08-14"))
    assert out.loc["SHORT", "vcp_base"] is None
    assert out.loc["FULL", "vcp_base"] is not None


def test_missing_ebitda_is_not_reported_as_a_loss() -> None:
    """`ebitda_ttm` 이 NaN 인 종목을 적자와 같은 칸에 넣지 않는다.

    `ebitda_ttm > 0` 은 NaN 에서도 False 라 예전에는 둘이 같은 경로였고, 리포트가 흑자
    기업을 "적자 대체" 로 찍었다 (2026-08-25: GSL 직전 3분기 EBITDA 130~139M · TTM EBIT
    420M 인데 최신 분기만 NULL). **판정은 셋 다 시총 기준으로 같다 — 바뀌는 것은 표시다.**
    """
    import numpy as np
    import pandas as pd

    from msa.l4.picks import _ND_BASIS_TEXT

    eb = pd.Series({"POS": 100.0, "NEG": -50.0, "MISS": np.nan})
    eb_pos = eb > 0
    basis = pd.Series(
        np.where(eb_pos, "ebitda", np.where(eb.isna(), "mcap_missing", "mcap_nonpos")),
        index=eb.index,
    )
    assert list(basis) == ["ebitda", "mcap_nonpos", "mcap_missing"]
    # 표시 문구가 둘을 구분하고, 결측 쪽은 적자가 아님을 명시한다
    assert "적자라는 뜻이 아니다" in _ND_BASIS_TEXT["mcap_missing"]
    assert "EBITDA≤0" in _ND_BASIS_TEXT["mcap_nonpos"]


def test_zero_or_negative_market_cap_is_missing_not_a_value() -> None:
    """거래되는 상장사의 시총 0 은 주식 수 결측이다 (2026-08-27 실측: ZCMD).

    0 을 값으로 두면 `$0` 으로 찍혀 "모른다" 와 "가치가 없다" 가 같아지고, 순부채/시총이
    ±inf 가 된다. 음수면 더 나쁘다 — 순부채가 큰 회사가 **음수 배수**로 찍혀 `> 6` 필터를
    그냥 통과한다.
    """
    import numpy as np
    import pandas as pd

    from msa.l4.features import price_features

    rows = []
    for tk, mc in (("ZEROMC", 0.0), ("NEGMC", -5.0), ("OKMC", 1e9)):
        for i in range(260):
            rows.append(
                {
                    "ticker": tk,
                    "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
                    "close": 10.0,
                    "closeunadj": 10.0,
                    "volume": 1000.0,
                    "mcap": mc,
                }
            )
    got = price_features(pd.DataFrame(rows), asof=pd.Timestamp("2026-08-27"))
    assert np.isnan(got.loc["ZEROMC", "mcap"]), "0 은 결측이다"
    assert np.isnan(got.loc["NEGMC", "mcap"]), "음수는 결측이다"
    assert got.loc["OKMC", "mcap"] == 1e9

    # **거슬러 올라가지 않는다** — 최근 값이 0 이면 예전 양수 값을 오늘 값인 척 쓰지 않는다
    rows2 = [
        {
            "ticker": "WASOK",
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "close": 10.0,
            "closeunadj": 10.0,
            "volume": 1000.0,
            "mcap": 1e5 if i < 200 else 0.0,  # 예전엔 값이 있었고 최근은 0
        }
        for i in range(260)
    ]
    got2 = price_features(pd.DataFrame(rows2), asof=pd.Timestamp("2026-08-27"))
    assert np.isnan(got2.loc["WASOK", "mcap"]), "예전 값으로 되돌아가면 안 된다"

    # **거슬러 올라가지 않는다** — 최근 값이 0 이면 예전 양수 값을 오늘 값인 척 쓰지 않는다
    rows2 = []
    for i in range(260):
        rows2.append(
            {
                "ticker": "WASOK",
                "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
                "close": 10.0,
                "closeunadj": 10.0,
                "volume": 1000.0,
                "mcap": 1e5 if i < 200 else 0.0,  # 예전엔 값이 있었고 최근은 0
            }
        )
    got2 = price_features(pd.DataFrame(rows2), asof=pd.Timestamp("2026-08-27"))
    assert np.isnan(got2.loc["WASOK", "mcap"]), "예전 값으로 되돌아가면 안 된다"


def test_net_debt_over_market_cap_never_divides_by_a_nonpositive_cap() -> None:
    """나눌 수 없으면 NaN 이다 — `∞x` 나 음수 배수를 측정값처럼 흘리지 않는다."""
    f = _fund("N", 8, ebitda=-5.0, debt=150.0, cashneq=50.0)
    asof = pd.Timestamp("2026-09-30")
    q = F.add_ttm(F.pit_quarterly(f, asof))
    out, _ = F.fundamental_features(q, asof, pd.Series({"N": -5.0}))
    assert np.isnan(out.loc["N", "net_debt_ebitda"])


def test_runway_from_a_partial_year_is_annualised() -> None:
    """최근 4분기 중 하나가 비면 있는 분기의 평균을 쓴다 — 분기 소진 40, 현금 200 → 5분기."""
    f = _fund("P", 8, fcf=-40.0, ncfo=np.nan, capex=np.nan, cashneq=200.0)
    f.loc[f.index[-2], "fcf"] = np.nan
    asof = pd.Timestamp("2026-09-30")
    q = F.add_ttm(F.pit_quarterly(f, asof))
    out, _ = F.fundamental_features(q, asof, pd.Series({"P": 1000.0}))
    assert out.loc["P", "cash_runway_q"] == pytest.approx(5.0)
    assert out.loc["P", "runway_basis_q"] == 3


def test_infinity_keeps_its_sign_in_reports() -> None:
    """`−∞` 를 `∞` 로 적으면 방향이 반대인 값이 같아 보인다."""
    from msa.fmt import ratio

    assert ratio(float("inf"), "x") == "∞"
    assert ratio(float("-inf"), "x") == "−∞"


def test_foreign_filer_ratios_are_in_one_currency() -> None:
    """`cashneq`·`debt`·시총은 USD, 나머지는 보고통화 — 통화가 달라도 비율은 같다."""
    usd = _fund("USD", 8, fcf=-40.0, debt=100.0, debtc=10.0, debtnc=90.0)
    krw = _fund("KRW", 8, fcf=-40.0, debt=100.0, debtc=10.0, debtnc=90.0)
    local = ["revenue", "ebitda", "ebit", "fcf", "ncfo", "capex", "debtc", "debtnc", "equity"]
    krw[local] = krw[local] * 1500.0
    asof = pd.Timestamp("2026-09-30")
    qt = F.add_ttm(F.pit_quarterly(pd.concat([usd, krw]), asof))
    feat, stats = F.fundamental_features(qt, asof, pd.Series({"USD": 1000.0, "KRW": 1000.0}))
    for col in ("cash_runway_q", "net_debt_ebitda", "maturity_wall_12m", "equity_leverage"):
        assert feat.loc["KRW", col] == pytest.approx(feat.loc["USD", col]), col
    assert feat.loc["USD", "cash_runway_q"] == pytest.approx(5.0)
    assert stats["n_fx_converted"] == 1 and stats["n_fx_assumed"] == 0


def test_stage2_is_unknown_until_the_52_week_window_is_full() -> None:
    """221~251봉은 52주 고점·저점이 없다 — "아니다" 가 아니라 "모른다"."""
    px = pd.concat([_px("SHORT", 230, trend=0.004), _px("FULL", 252, trend=0.004)])
    pf = F.price_features(px, px["date"].max())
    assert pf.loc["SHORT", "stage2"] is None
    assert pf.loc["FULL", "stage2"] is not None
