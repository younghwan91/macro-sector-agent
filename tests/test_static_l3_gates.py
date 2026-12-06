"""Boundary cases for `msa.l3.gates` and the `Axis1Inputs` properties it relies on."""

from __future__ import annotations

from typing import Any

import pytest

from msa.l3.contracts import Axis1Inputs
from msa.l3.gates import (
    CAPEX_BELOW1_QTRS,
    CONF_CAP_ON_DEATH,
    PORTFOLIO_MIN_CONFIDENCE,
    AxisVerdicts,
    ConfidenceInputs,
    GateResult,
    apply_gates,
    cycle_confidence,
)
from msa.status import Axis1Status


def _a1(
    status: str = "ok_fallback",
    pre: str | None = "cycle",
    post: str | None = "cycle",
    split: bool | None = False,
) -> Axis1Inputs:
    return Axis1Inputs(
        axis1_status=status,
        unit_source=None,
        verdict_pre_ss=pre,
        verdict_post_ss=post,
        unit_cagr_10y=None,
        unit_cagr_5y=None,
        unit_cagr_10y_median=None,
        sign_split=split,
        ss_n=None,
        ss_coverage=None,
        ma_flag=None,
        exit_count=None,
    )


def _v(a1: str = "cycle", a3: str = "cycle", a5: str = "warning") -> AxisVerdicts:
    return AxisVerdicts(a1, "cycle", a3, "cycle", a5)


def _ci(v: AxisVerdicts, **kw: Any) -> ConfidenceInputs:
    base: dict[str, Any] = {
        "capex_to_da_qtrs_below1": None,
        "axis4_strong_cycle": False,
        "axis5_severe": False,
        "small_sample": False,
        "short_hist": False,
    }
    base.update(kw)
    return ConfidenceInputs(verdicts=v, **base)


def _gate(v: AxisVerdicts, axis1: Axis1Inputs | None = None, **kw: Any) -> GateResult:
    base: dict[str, Any] = {
        "confidence": 0.7,
        "referee_ruling": None,
        "referee_evidence_refs": (),
        "referee_refs_valid": True,
        "secular_risk": False,
        "debt_24m_over_half": False,
    }
    base.update(kw)
    return apply_gates(v, axis1 or _a1(), **base)


# ---------------------------------------------------------------- cycle_confidence


def test_death_cap_is_derived_below_the_portfolio_floor() -> None:
    assert pytest.approx(0.35) == CONF_CAP_ON_DEATH
    assert CONF_CAP_ON_DEATH < PORTFOLIO_MIN_CONFIDENCE


def test_capex_term_starts_exactly_at_eight_quarters() -> None:
    # gates.py `>= CAPEX_BELOW1_QTRS`
    assert CAPEX_BELOW1_QTRS == 8
    at = cycle_confidence(_ci(_v(), capex_to_da_qtrs_below1=8.0))
    below = cycle_confidence(_ci(_v(), capex_to_da_qtrs_below1=7.99))
    none = cycle_confidence(_ci(_v(), capex_to_da_qtrs_below1=None))
    assert "axis2_capex_below1_8q" in at.terms
    assert "axis2_capex_below1_8q" not in below.terms
    assert "axis2_capex_below1_8q" not in none.terms


def test_terminal_death_triggers_axis5_term_without_the_flag() -> None:
    r = cycle_confidence(_ci(_v(a5="death"), axis5_severe=False))
    assert r.terms["axis5_severe"] == pytest.approx(-0.15)
    both = cycle_confidence(_ci(_v(a5="death"), axis5_severe=True))
    assert both.terms == r.terms  # the term is applied once, not twice


def test_death_cap_never_raises_a_lower_value() -> None:
    # 0.5 - 0.15 (axis3 warning) - 0.10 (small sample) = 0.25 < cap 0.35
    r = cycle_confidence(_ci(_v("death", a3="warning"), small_sample=True))
    assert r.cap == CONF_CAP_ON_DEATH
    assert r.raw == pytest.approx(0.25) and r.value == pytest.approx(0.25)


def test_short_history_alone_costs_ten_points() -> None:
    r = cycle_confidence(_ci(_v(), short_hist=True))
    # 0.5 + 0.15 (axis1 cycle) + 0.15 (axis3 cycle) - 0.10
    assert r.value == pytest.approx(0.70)
    assert r.terms["small_sample_or_short_hist"] == pytest.approx(-0.10)


# ---------------------------------------------------------------- apply_gates


def test_confidence_exactly_at_floor_is_eligible() -> None:
    assert _gate(_v(), confidence=PORTFOLIO_MIN_CONFIDENCE).portfolio_eligible
    assert not _gate(_v(), confidence=PORTFOLIO_MIN_CONFIDENCE - 1e-4).portfolio_eligible


def test_whitespace_ruling_counts_as_no_ruling() -> None:
    g = _gate(_v("contested"), referee_ruling="   ", referee_evidence_refs=(1,))
    assert g.status == "rejected" and g.path == "hard_gate"
    assert g.reason.startswith("referee_ruling 없음")


def test_contested_axis1_inputs_alone_open_the_first_gate() -> None:
    # verdicts say cycle, but the L1 inputs flip across the SS correction
    a = _a1(pre="death", post="warning")
    g = _gate(_v(), axis1=a, referee_ruling="r", referee_evidence_refs=(2,))
    assert g.status == "contested" and not g.portfolio_eligible


def test_as_dict_minimal_pass_has_no_optional_keys() -> None:
    d = _gate(_v()).as_dict()
    assert set(d) == {
        "status",
        "portfolio_eligible",
        "rule",
        "axis_verdicts",
        "reason",
        "eligibility_scope",
    }


def test_as_dict_rejected_without_ruling_has_path_but_no_referee_keys() -> None:
    d = _gate(_v("contested")).as_dict()
    assert d["status"] == "rejected" and d["path"] == "hard_gate"
    assert "referee_ruling" not in d and "referee_evidence_refs" not in d


def test_as_dict_carries_ruling_even_when_rejected_for_missing_refs() -> None:
    d = _gate(_v("contested"), referee_ruling="x", referee_evidence_refs=()).as_dict()
    assert d["status"] == "rejected"
    assert d["referee_ruling"] == "x" and d["referee_evidence_refs"] == []


def test_as_dict_held_contested_lists_refs() -> None:
    d = _gate(_v("contested"), referee_ruling="r", referee_evidence_refs=(4, 7)).as_dict()
    assert d["status"] == "contested" and d["referee_evidence_refs"] == [4, 7]
    assert "path" not in d


# ---------------------------------------------------------------- Axis1Inputs


def test_external_series_is_physical_source() -> None:
    a = _a1(status="ok_external")
    assert a.available and a.unit_series_source == "physical_series"
    assert not a.contested and a.verdict == "cycle"


def test_fallback_is_revenue_proxy_and_enum_values_work() -> None:
    assert _a1(status="ok_fallback").unit_series_source == "revenue_proxy"
    assert _a1(status=Axis1Status.OK_EXTERNAL).available


@pytest.mark.parametrize(
    ("status", "post"),
    [
        ("data_missing", "cycle"),
        ("not_declared", "cycle"),
        ("ok_external", None),
        ("ok_external", "contested"),
        ("ok_external", "not_applicable"),
    ],
)
def test_unavailable_axis1_is_never_contested(status: str, post: str | None) -> None:
    a = _a1(status=status, pre="death", post=post, split=True)
    assert not a.available
    assert not a.contested  # contracts.py: unavailable -> False
    assert a.verdict == "not_applicable" and a.unit_series_source == "none"


def test_sign_split_alone_is_contested_and_none_is_not() -> None:
    assert _a1(split=True).contested and _a1(split=True).verdict == "contested"
    assert not _a1(split=None).contested
    assert _a1(pre="warning", post="cycle").verdict == "contested"
