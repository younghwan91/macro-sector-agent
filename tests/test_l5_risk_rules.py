"""L5 위험 모형의 눈금과 절단 — 연율화 · 기준일 · 가장 나쁜 사례 · 현금 하한 · 편입 관문."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from msa.l5 import risk
from msa.l5.optimize import CAP_STOCK, OptimizeError
from msa.l5.run import _eligibility, equalize_uninformed_themes
from test_l5_portfolio import _cases_verified, _problem, _thesis, solve


def _daily(returns: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"u": returns}, index=pd.bdate_range("2026-01-01", periods=len(returns)))


def test_covariance_is_annual_and_stops_at_asof() -> None:
    """연율화가 빠지면 변동성이 √12 배 작아져 낙폭 예산이 아무것도 묶지 않는다."""
    idx = pd.date_range("2021-01-31", periods=72, freq="ME")
    m = pd.DataFrame(
        {"a": np.tile([0.05, -0.05], 36), "b": np.tile([0.03, 0.03, -0.03, -0.03], 18)}, index=idx
    )
    m.iloc[-12:] *= 5  # 기준일 뒤의 큰 움직임은 보이면 안 된다
    c = risk.theme_covariance(m, ["a", "b"], asof=idx[59], shrink_delta=0.0)
    assert c.sigma[0, 0] == pytest.approx(12 * 0.05**2 * 60 / 59)


def test_scenario_loss_uses_the_drawdown_as_of_the_date() -> None:
    d = _daily([0.0, -0.2, -0.25, 0.0, -0.5, 0.0])
    r = risk.scenario_losses_for_themes(
        ["u"],
        clusters={"u": None},
        daily_ew=d,
        cases=_cases_verified("u", 0.9),
        asof=d.index[3],
    )["u"]
    assert r.entry_drawdown == pytest.approx(0.4)
    assert r.case_term == pytest.approx(1 - 0.1 / 0.6)


def test_historical_term_starts_from_todays_drawdown() -> None:
    levels = pd.Series([100.0, 80.0, 60.0, 100.0, 80.0, 80.0])
    r = risk.scenario_losses_for_themes(
        ["u"],
        clusters={"u": None},
        daily_ew=_daily(levels.pct_change().fillna(0.0).tolist()),
        cases=_cases_verified("u", 0.9),
    )["u"]
    assert r.hist_term == pytest.approx(0.25)


def test_worst_matching_case_wins() -> None:
    mild, harsh = _cases_verified("u", 0.6), _cases_verified("u", 0.9)
    field = dataclasses.fields(mild)[0].name
    both = dataclasses.replace(mild, **{field: (*getattr(mild, field), *getattr(harsh, field))})
    hist = risk.HistoricalDrawdown("u", 0.5, 0.1, (), ("a", "b"))
    loss = risk.scenario_loss("u", cluster=None, hist=hist, cases=both, entry_drawdown=0.0)
    assert loss.case_raw == 0.9


def test_cash_floor_binds_when_nothing_else_does() -> None:
    n = 8
    s = solve(
        _problem(
            tickers=tuple("ABCDEFGH"),
            themes=tuple("abcdefgh"),
            classes=("x",) * 4 + ("y",) * 4,
            clusters=(None,) * n,
            coef=(1.0,) * n,
            sigma=np.eye(n) * 1e-4,
            scenario_loss=(None,) * n,
            adv20_usd=(None,) * n,
            min_weight=(0.0,) * n,
        )
    )
    assert s.cash == pytest.approx(0.15, abs=1e-4)


def test_confident_but_contested_thesis_is_not_eligible() -> None:
    ok, why = _eligibility(_thesis("u", 0.8, portfolio_eligible=False, gate_status="contested"))
    assert not ok and "contested" in why


def test_a_halted_name_gets_no_weight_and_a_missing_adv_is_reported() -> None:
    """거래대금 0 은 값이다 — 결측으로 읽으면 거래 정지 종목이 상한 없이 실린다 (docs/07 C4)."""
    tickers = ("HALT", "LIQ", "UNKNOWN")
    sol = solve(_problem(tickers=tickers, adv20_usd=(0.0, 1e9, None), capital_usd=1e6))
    assert sol.weights["HALT"] == pytest.approx(0.0, abs=1e-6)
    assert sol.weights["LIQ"] > 0.05
    assert sol.c4_skipped == ("UNKNOWN",)
    assert sol.bounds["HALT"] == (0.0, 0.0)


def test_solver_rounding_is_not_a_cap_breach() -> None:
    picks = [SimpleNamespace(ticker=t, theme="t1") for t in ("A", "B")]
    warns: list[str] = []
    w = {"A": CAP_STOCK + 1.3e-10, "B": CAP_STOCK + 1.3e-10}
    got = equalize_uninformed_themes(w, picks, [None, None], warns)  # type: ignore[arg-type]
    assert got == {"A": CAP_STOCK, "B": CAP_STOCK}
    assert not any("되돌리지 못한" in x for x in warns)


def test_a_floor_above_the_liquidity_cap_names_the_ticker() -> None:
    with pytest.raises(OptimizeError, match=r"HALT.*min_weight"):
        solve(
            _problem(
                tickers=("HALT", "B", "C"),
                adv20_usd=(0.0, 1e9, 1e9),
                min_weight=(0.02, 0.0, 0.0),
                capital_usd=1e6,
            )
        )
