"""Edge cases for pure helpers in `msa.l5.risk` (drawdowns, gap counting, shrinkage, ENB)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from msa.l5 import risk

# ---------------------------------------------------------------- current_drawdown


def _lvl(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2024-01-01", periods=len(values), freq="D"))


def test_current_drawdown_basic_and_at_new_high() -> None:
    assert risk.current_drawdown(_lvl([1.0, 2.0, 1.5])) == pytest.approx(0.25)
    assert risk.current_drawdown(_lvl([1.0, 2.0, 3.0])) == 0.0


def test_current_drawdown_ignores_missing_values() -> None:
    assert risk.current_drawdown(_lvl([np.nan, 4.0, np.nan, 3.0, np.nan])) == pytest.approx(0.25)


@pytest.mark.parametrize("values", [[], [np.nan, np.nan], [0.0, 0.0], [-1.0, -2.0]])
def test_current_drawdown_without_a_positive_peak_is_none(values: list[float]) -> None:
    # risk.py: empty -> None; `not peak > 0` -> None
    assert risk.current_drawdown(_lvl(values)) is None


# ---------------------------------------------------------------- further_loss_from


def test_further_loss_from_peak_is_the_case_drawdown() -> None:
    assert risk.further_loss_from(0.6, 0.0) == pytest.approx(0.6)


def test_further_loss_from_partway_down() -> None:
    # 1 - (1 - 0.6) / (1 - 0.5) = 0.2
    assert risk.further_loss_from(0.6, 0.5) == pytest.approx(0.2)


def test_further_loss_is_clipped_at_zero_below_the_case_trough() -> None:
    assert risk.further_loss_from(0.5, 0.5) == 0.0
    assert risk.further_loss_from(0.3, 0.5) == 0.0


@pytest.mark.parametrize(
    ("case", "entry"),
    [(0.5, 1.0), (0.5, -0.1), (1.1, 0.2), (-0.1, 0.2), (math.nan, 0.2), (0.5, math.nan)],
)
def test_further_loss_out_of_range_inputs_are_zero(case: float, entry: float) -> None:
    assert risk.further_loss_from(case, entry) == 0.0


def test_further_loss_of_a_total_wipeout_case_is_everything() -> None:
    """낙폭 100% 사례가 0.0 ("더 내려갈 것이 없다")으로 나오면 안 된다."""
    assert risk.further_loss_from(1.0, 0.5) == 1.0


# ---------------------------------------------------------------- filled_gap_days / index_level


def test_filled_gap_days_counts_only_after_first_observation() -> None:
    daily = pd.DataFrame(
        {
            "a": [np.nan, 0.01, np.nan, np.nan, 0.02],
            "b": [np.nan] * 5,
            "c": [0.0, 0.0, 0.0, 0.0, 0.0],
        },
        index=pd.date_range("2024-01-01", periods=5, freq="D"),
    )
    assert risk.filled_gap_days(daily) == {"a": 2, "b": 0, "c": 0}


def test_filled_gap_days_keys_are_strings() -> None:
    daily = pd.DataFrame({1: [0.1, np.nan]}, index=pd.date_range("2024-01-01", periods=2))
    assert risk.filled_gap_days(daily) == {"1": 1}


def test_index_level_is_nan_before_first_observation_and_flat_over_gaps() -> None:
    lvl = risk.index_level(pd.Series([np.nan, 0.1, np.nan, -0.5]))
    assert np.isnan(lvl.iloc[0])
    assert lvl.iloc[1:].tolist() == pytest.approx([1.1, 1.1, 0.55])


# ---------------------------------------------------------------- monthly_returns


def test_monthly_returns_compound_and_keep_empty_months_nan() -> None:
    idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-02-05", "2024-03-04"])
    daily = pd.DataFrame({"t": [0.1, np.nan, 0.1, np.nan, -0.5]}, index=idx)
    m = risk.monthly_returns(daily)["t"]
    assert list(m.index.strftime("%Y-%m-%d")) == ["2024-01-31", "2024-02-29", "2024-03-31"]
    assert m.iloc[0] == pytest.approx(0.21)  # 1.1 * 1.0 * 1.1 - 1
    assert np.isnan(m.iloc[1])  # February has no observation at all
    assert m.iloc[2] == pytest.approx(-0.5)


# ---------------------------------------------------------------- shrink_constant_correlation


@pytest.mark.parametrize("delta", [-0.01, 1.01])
def test_shrinkage_delta_outside_unit_interval_is_refused(delta: float) -> None:
    with pytest.raises(ValueError, match="delta"):
        risk.shrink_constant_correlation(np.eye(2), delta)


def test_shrinkage_of_degenerate_sizes() -> None:
    one = np.array([[0.04]])
    out = risk.shrink_constant_correlation(one, 0.5)
    assert np.array_equal(out, one) and out is not one
    assert risk.shrink_constant_correlation(np.zeros((0, 0)), 0.5).shape == (0, 0)


def test_shrinkage_with_a_zero_variance_asset_stays_finite() -> None:
    s = np.array([[0.04, 0.0], [0.0, 0.0]])
    out = risk.shrink_constant_correlation(s, 0.5)
    assert np.isfinite(out).all()
    assert np.allclose(out, s)  # rbar = 0, target = diag(s) = s


# ---------------------------------------------------------------- effective_number_of_bets


def test_enb_single_asset_is_one_bet() -> None:
    r = risk.effective_number_of_bets(np.array([[0.04]]), np.array([1.0]))
    assert r.enb == pytest.approx(1.0)
    assert r.p_top3 == pytest.approx((1.0, 0.0, 0.0))
    assert r.n_factors == 1 and r.port_var == pytest.approx(0.04)


def test_enb_zero_covariance_is_no_position() -> None:
    r = risk.effective_number_of_bets(np.zeros((2, 2)), np.array([0.5, 0.5]))
    assert r.enb == 0.0 and r.n_factors == 0 and r.port_var == 0.0


# ---------------------------------------------------------------- similar_regime_drawdown


def test_two_episodes_second_one_ongoing() -> None:
    # dd: 0, -0.6, -0.7, 0 (recovered), -0.5 (exactly at threshold), -0.55
    h = risk.similar_regime_drawdown(
        _lvl([100.0, 40.0, 30.0, 100.0, 50.0, 45.0]), theme="t", threshold=0.5
    )
    assert len(h.episodes) == 2
    first, second = h.episodes
    assert (first.entry_date, first.trough_date) == ("2024-01-02", "2024-01-03")
    assert first.loss_from_entry == pytest.approx(0.25) and not first.ongoing
    assert (second.entry_date, second.trough_date) == ("2024-01-05", "2024-01-06")
    assert second.loss_from_entry == pytest.approx(0.1) and second.ongoing
    assert h.max_loss == pytest.approx(0.25)
    assert h.history == ("2024-01-01", "2024-01-06")
    assert h.as_dict()["n_episodes"] == 2
