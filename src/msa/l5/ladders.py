"""사다리 · 스탑 · TP — `docs/07-portfolio.md` §3·§4·§5 의 산술.

전부 **선언값**이다. 표는 문서의 것이고 여기서는 숫자를 만들지 않는다 (`CLAUDE.md` §1).

| 항목 | 값 | 출처 |
|---|---|---|
| 물타기 3단 (c 구간별) | ≥0.75: 60/25/15 · [0.6,0.75): 50/30/20 · [0.5,0.6): 35/35/30 | §3 |
| 2단·3단 발동가 | 초기가 −13% · −23% ("−12~15%"·"−22~25%" 의 기준점; §4 표의 0.87·0.77) | §3·§4 |
| Tier-2 자본 스탑 | **평단** −35%, 또는 포지션 손실 = 총자본 8% — **둘 중 먼저 오는 쪽** | §4 |
| 손실 기여 | 테마 상한 0.35 × Tier-2 0.35 = 총자본의 12.25% (= 예산 30% 의 40.8%) | §4 |
| 시간 스탑 | 기준일 + `horizon_months[1]` 개월, **AND** 충족 트리거 0건 | §4 |
| TP1 · TP2 · 러너 | 1/3 씩 — P50 또는 +2R · P75 또는 직전 고점 50% 회복 · 트레일 −25%/10주선 | §5 |
| `R` | 초기 진입가 − Tier-2 스탑가 | §5 |

M0.1 에서 정정한 산술을 이 모듈이 재현해야 한다 (테스트가 잰다):
50/30/20 사다리 → 평단 0.9150 (초기가 −8.5%), Tier-2 0.5948 (초기가 **−40.5%**), 손실 기여 12.25%.

> 물타기는 가격이 아니라 **논지 상태**에 조건부다 — 무효화 1건이라도 `fired` 면 추가 매수 금지.
> 이 모듈은 가격 조건을 계산할 뿐이고, 논지 조건은 계획서에 **함께** 찍힌다 (`plan.py`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

import pandas as pd

from msa.errors import RefusedInput
from msa.l5.inputs import Pick, ThesisInput

#: 확신도 구간 → 사다리 비율 (1단 / 2단 / 3단). 선언값 (docs/07 §3)
LADDER_HIGH: tuple[float, float, float] = (0.60, 0.25, 0.15)
LADDER_MID: tuple[float, float, float] = (0.50, 0.30, 0.20)
LADDER_LOW: tuple[float, float, float] = (0.35, 0.35, 0.30)
LADDER_C_HIGH = 0.75
LADDER_C_MID = 0.60
LADDER_C_MIN = 0.50  # = C6 최소 확신도

ADD2_DRAWDOWN = 0.13
ADD3_DRAWDOWN = 0.23
TIER2_FROM_AVG = 0.35
TIER2_CAPITAL_LOSS = 0.08
#: Tier-2 규칙 이름 — 계획서·CSV·`positions.yaml`·`msa check` 가 같은 문자열을 쓴다.
TIER2_RULE_AVG = "avg−35%"
TIER2_RULE_CAPITAL = "capital 8%"
THEME_CAP_FOR_LOSS = 0.35  # C3 테마 상한 — 손실 기여 계산용
TP1_R_MULTIPLE = 2.0
TP2_PEAK_RECOVERY = 0.50
RUNNER_TRAIL = 0.25
RUNNER_MA_WEEKS = 10


class LadderError(RefusedInput, ValueError):
    """사다리를 만들 수 없다 — 확신도가 C6 최소치 미만이다."""


def ladder_fractions(c: float) -> tuple[float, float, float]:
    """확신도 → 사다리 3단 비율. c < 0.5 는 편입 불가이므로 예외.

    Args:
        c: 사이클 확신도 [0,1].

    Returns:
        (1단, 2단, 3단) 비율 — 합은 1.

    Raises:
        LadderError: `c < LADDER_C_MIN` 일 때.
    """
    if c >= LADDER_C_HIGH:
        return LADDER_HIGH
    if c >= LADDER_C_MID:
        return LADDER_MID
    if c >= LADDER_C_MIN:
        return LADDER_LOW
    raise LadderError(f"c={c:.2f} < {LADDER_C_MIN} — C6 최소 확신도 미달, 사다리를 만들지 않는다")


@dataclass(frozen=True)
class LadderMath:
    """초기 진입가 = 1.0 으로 정규화한 사다리 산술 (docs/07 §4 표).

    Attributes:
        fractions: 사다리 3단 비율.
        leg_prices: 각 단의 발동가 (초기가 배수).
        avg_cost: 완납 평단 (초기가 배수).
        avg_vs_initial: 평단 / 초기가 − 1 (음수).
        tier2_price: 평단 −35% 가격 (초기가 배수).
        tier2_vs_initial: Tier-2 가격 / 초기가 − 1.
        loss_contribution_at_theme_cap: 테마 상한 × Tier-2 손실률 (총자본 대비).
    """

    fractions: tuple[float, float, float]
    leg_prices: tuple[float, float, float]  # 1.0 · 1−ADD2 · 1−ADD3
    avg_cost: float  # 완납 평단 (초기가 대비 배수)
    avg_vs_initial: float  # 평단/초기가 − 1  (음수)
    tier2_price: float  # 평단 × (1 − 0.35)
    tier2_vs_initial: float  # tier2/초기가 − 1
    loss_contribution_at_theme_cap: float  # 0.35 × 0.35

    def as_dict(self) -> dict[str, object]:
        """필드 전부를 dict 로 (`dataclasses.asdict`).

        Returns:
            진단 JSON 용 dict.
        """
        return asdict(self)


def ladder_math(c: float) -> LadderMath:
    """확신도 → 초기가 1.0 기준 사다리 산술 (발동가·평단·Tier-2·손실 기여).

    Args:
        c: 사이클 확신도.

    Returns:
        정규화한 사다리 산술.

    Raises:
        LadderError: `c < LADDER_C_MIN` 일 때.
    """
    f = ladder_fractions(c)
    legs = (1.0, 1.0 - ADD2_DRAWDOWN, 1.0 - ADD3_DRAWDOWN)
    avg = sum(fi * pi for fi, pi in zip(f, legs, strict=True))
    t2 = avg * (1.0 - TIER2_FROM_AVG)
    return LadderMath(
        fractions=f,
        leg_prices=legs,
        avg_cost=avg,
        avg_vs_initial=avg - 1.0,
        tier2_price=t2,
        tier2_vs_initial=t2 - 1.0,
        loss_contribution_at_theme_cap=THEME_CAP_FOR_LOSS * TIER2_FROM_AVG,
    )


@dataclass(frozen=True)
class Tier2Rules:
    """Tier-2 두 규칙의 발동 수준과 **먼저 오는(= 높은) 쪽**. `docs/07` §4 "둘 중 먼저 오는 쪽".

    전부 **기준가 배수**다 — 기준가에 곱하면 가격이 된다. 기준가를 무엇으로 놓느냐가
    호출자의 몫이고, 그 자리에 따라 세 곳에서 같은 함수를 쓴다:

    | 호출자 | `basis` (기준가) | `weight` (그 시점 포지션 비중) |
    |---|---|---|
    | `build_position_plan` (완납 투영) | 초기가 1.0 → `avg_cost` | 목표비중 |
    | `l5/positions.py` (1단만 체결) | 초기가 1.0 (= 그 시점 평단) | 목표비중 × 1단 비율 |
    | `ops/check.py` (현재 체결 상태) | 실제 평단 | 목표비중 × 체결된 단 비율 |

    비중이 `TIER2_CAPITAL_LOSS` 이하면 자본 규칙은 −100% 보다 멀어 **없다** (`None`).

    Attributes:
        avg_rule: 평단 −35% 규칙의 수준 (기준가 배수).
        capital_rule: 자본 8% 규칙의 수준. 비중이 8% 이하면 None.
        effective: 둘 중 높은(먼저 오는) 쪽.
        rule: 이긴 규칙 이름 (`TIER2_RULE_AVG`·`TIER2_RULE_CAPITAL`).
    """

    avg_rule: float  # 평단 × (1 − 0.35)
    capital_rule: float | None  # 평단 × (1 − 0.08/w) — w ≤ 0.08 이면 없음
    effective: float  # 둘 중 높은(먼저 오는) 쪽
    rule: str  # TIER2_RULE_AVG | TIER2_RULE_CAPITAL


def tier2_rules(avg_basis: float, weight: float) -> Tier2Rules:
    """평단(배수 또는 가격)과 그 시점 포지션 비중 → Tier-2 두 규칙과 유효 스탑.

    **선언된 두 값만 쓴다** — `TIER2_FROM_AVG` 0.35 · `TIER2_CAPITAL_LOSS` 0.08 (`docs/07` §4).

    Args:
        avg_basis: 기준 평단 (배수 또는 가격).
        weight: 그 시점 포지션 비중 (총자본 대비). 0 이하면 자본 규칙은 없다.

    Returns:
        두 규칙과 유효 스탑. 같으면 평단 규칙을 유효로 본다.
    """
    avg_rule = avg_basis * (1.0 - TIER2_FROM_AVG)
    cap_rule: float | None = None
    if weight > 0:
        loss_frac = TIER2_CAPITAL_LOSS / weight
        if loss_frac < 1.0:
            cap_rule = avg_basis * (1.0 - loss_frac)
    if cap_rule is not None and cap_rule > avg_rule:
        return Tier2Rules(avg_rule, cap_rule, cap_rule, TIER2_RULE_CAPITAL)
    return Tier2Rules(avg_rule, cap_rule, avg_rule, TIER2_RULE_AVG)


def add_months(d: date, months: int) -> date:
    """달력 개월을 더한다 (`pd.DateOffset` — 달 끝은 그 달의 마지막 날로 맞춘다).

    Args:
        d: 기준일.
        months: 더할 개월 수.

    Returns:
        더한 날짜.
    """
    ts = pd.Timestamp(d) + pd.DateOffset(months=months)
    return ts.date()


@dataclass(frozen=True)
class PositionPlan:
    """종목 하나의 매매계획 — 비중·사다리·스탑·TP. 가격은 `entry_price` 가 있을 때만 채워진다.

    Attributes:
        ticker: 티커.
        theme: 테마 id.
        role: `picks.csv` 의 role.
        target_weight: 목표 비중 (총자본 대비).
        c: 사이클 확신도.
        ladder: 정규화한 사다리 산술.
        leg_weights: 단별 비중 (목표비중 × 비율).
        split_first_leg: 1단을 나누는가.
        entry_price: 기준가. 없으면 가격 필드는 전부 None.
        leg_prices: 단별 발동가 (달러).
        tier1_invalidations: Tier-1 스탑 — 논지 무효화 조건.
        tier2_price: 평단 −35% 규칙의 가격.
        tier2_capital_rule_price: 자본 8% 규칙의 가격.
        tier2_effective_price: 유효 Tier-2 가격.
        tier2_rule: 이긴 규칙 이름.
        tier2_effective_vs_initial: 유효 스탑의 초기가 대비 하락률.
        tier2_capital_rule_vs_initial: 자본 규칙의 초기가 대비 하락률.
        time_stop: 시간 스탑 날짜 (기준일 + 지평 상한).
        horizon_months: 지평 `(lo, hi)` 개월.
        r_unit: R = 초기가 − 유효 Tier-2 가격.
        tp1_price: +2R 가격.
        tp1_p50_price: 밸류 P50 회복가.
        tp2_r_price: 직전 고점 50% 회복가.
        tp2_p75_price: 밸류 P75 회복가.
        triggers: 논지 트리거.
        notes: L4 표기용 메모.
    """

    ticker: str
    theme: str
    role: str
    target_weight: float
    c: float
    ladder: LadderMath
    leg_weights: tuple[float, float, float]  # 목표비중 × 비율
    split_first_leg: bool
    entry_price: float | None
    leg_prices: tuple[float | None, float | None, float | None]
    tier1_invalidations: tuple[str, ...]
    tier2_price: float | None  # 평단 −35% 규칙의 가격 (규칙이 져도 참고로 남긴다)
    tier2_capital_rule_price: float | None  # 포지션 손실 = 총자본 8% 가 되는 가격 (평단 기준)
    tier2_effective_price: float | None  # 둘 중 먼저 오는(높은) 쪽
    tier2_rule: str  # TIER2_RULE_AVG | TIER2_RULE_CAPITAL
    #: **유효** 스탑의 초기가 대비 하락률 — 가격이 없어도 배수로 계산된다.
    #: 계획서·CSV 는 반드시 `tier2_effective_price` 와 **이 값**을 짝으로 찍는다.
    tier2_effective_vs_initial: float
    tier2_capital_rule_vs_initial: float | None
    time_stop: date
    horizon_months: tuple[int, int]
    r_unit: float | None  # 초기가 − Tier2 유효가
    tp1_price: float | None  # max(P50, entry + 2R) 가 아니라 "또는" — 둘 다 적는다
    tp1_p50_price: float | None
    tp2_r_price: float | None  # 직전 고점 50% 회복가
    tp2_p75_price: float | None
    triggers: tuple[str, ...]
    #: L4 가 `picks.csv` 에 적은 표기용 메모(선정 라벨·관찰 지표·플래그). 판단이 아니라 값이다 —
    #: 2026-10-05 까지 L5 가 받기만 하고 계획서에 찍지 않았다 (`docs/16` #43).
    notes: str = ""

    @property
    def tier2_vs_initial(self) -> float:
        """**평단 −35% 규칙**의 초기가 대비 하락률 (`docs/07` §4 표의 −39.4/−40.5/−42.4%).

        자본 8% 규칙이 이기면 유효 스탑은 이 값이 **아니다** — 표시용 짝은
        `tier2_effective_vs_initial` 이다.
        """
        return self.ladder.tier2_vs_initial

    @property
    def runner_trail(self) -> float:
        """러너 트레일 폭 (`RUNNER_TRAIL`, 고점 대비 하락률)."""
        return RUNNER_TRAIL

    def as_dict(self) -> dict[str, object]:
        """진단 JSON 키 — 순서 포함 그대로 (파생 속성 둘도 같은 자리에 넣는다).

        Returns:
            JSON 직렬화용 dict (날짜는 문자열, 튜플은 목록).
        """
        return {
            "ticker": self.ticker,
            "theme": self.theme,
            "role": self.role,
            "target_weight": self.target_weight,
            "c": self.c,
            "ladder": self.ladder.as_dict(),
            "leg_weights": list(self.leg_weights),
            "split_first_leg": self.split_first_leg,
            "entry_price": self.entry_price,
            "leg_prices": list(self.leg_prices),
            "tier1_invalidations": list(self.tier1_invalidations),
            "tier2_price": self.tier2_price,
            "tier2_vs_initial": self.tier2_vs_initial,
            "tier2_capital_rule_price": self.tier2_capital_rule_price,
            "tier2_capital_rule_vs_initial": self.tier2_capital_rule_vs_initial,
            "tier2_effective_price": self.tier2_effective_price,
            "tier2_effective_vs_initial": self.tier2_effective_vs_initial,
            "tier2_rule": self.tier2_rule,
            "time_stop": str(self.time_stop),
            "horizon_months": list(self.horizon_months),
            "r_unit": self.r_unit,
            "tp1_price": self.tp1_price,
            "tp1_p50_price": self.tp1_p50_price,
            "notes": self.notes,
            "tp2_r_price": self.tp2_r_price,
            "tp2_p75_price": self.tp2_p75_price,
            "runner_trail": self.runner_trail,
            "triggers": list(self.triggers),
        }


def build_position_plan(
    pick: Pick, thesis: ThesisInput, *, target_weight: float, asof: date
) -> PositionPlan:
    """비중 하나와 논지 하나로 그 종목의 사다리·스탑·TP 를 만든다.

    Args:
        pick: 종목 후보.
        thesis: 그 테마의 논지.
        target_weight: 목표 비중 (총자본 대비).
        asof: 기준일 — 시간 스탑의 시작점.

    Returns:
        종목 매매계획. `entry_price` 가 없거나 0 이하면 가격 필드는 None 이다.

    Raises:
        LadderError: 확신도가 `LADDER_C_MIN` 미만일 때.
    """
    c = thesis.cycle_confidence
    lm = ladder_math(c)
    f = lm.fractions
    leg_w = (target_weight * f[0], target_weight * f[1], target_weight * f[2])
    e = pick.entry_price
    # 두 규칙은 **완납 평단**(초기가 = 1.0 기준) 과 목표비중에서 배수로 먼저 나온다 —
    # 가격이 없어도 "초기가 대비 몇 %" 는 계산되므로 계획서의 짝이 어긋나지 않는다.
    rules = tier2_rules(lm.avg_cost, target_weight)
    rule = rules.rule
    leg_px: tuple[float | None, float | None, float | None]
    t2_px: float | None
    cap_px: float | None
    eff_px: float | None
    r_unit: float | None = None
    tp1_px: float | None = None
    tp2_px: float | None = None
    if e is not None and e > 0:
        leg_px = (e, e * lm.leg_prices[1], e * lm.leg_prices[2])
        t2_px = e * rules.avg_rule
        cap_px = None if rules.capital_rule is None else e * rules.capital_rule
        eff_px = e * rules.effective
        r_unit = e - eff_px
        tp1_px = e + TP1_R_MULTIPLE * r_unit
        if pick.prev_cycle_peak_price is not None and pick.prev_cycle_peak_price > e:
            tp2_px = e + TP2_PEAK_RECOVERY * (pick.prev_cycle_peak_price - e)
    else:
        leg_px = (None, None, None)
        t2_px = cap_px = eff_px = None
    return PositionPlan(
        ticker=pick.ticker,
        theme=pick.theme,
        role=pick.role,
        target_weight=target_weight,
        c=c,
        ladder=lm,
        leg_weights=leg_w,
        split_first_leg=pick.split_first_leg,
        entry_price=e,
        leg_prices=leg_px,
        tier1_invalidations=thesis.invalidations,
        tier2_price=t2_px,
        tier2_capital_rule_price=cap_px,
        tier2_effective_price=eff_px,
        tier2_rule=rule,
        tier2_effective_vs_initial=rules.effective - 1.0,
        tier2_capital_rule_vs_initial=(
            None if rules.capital_rule is None else rules.capital_rule - 1.0
        ),
        time_stop=add_months(asof, thesis.horizon_months[1]),
        horizon_months=thesis.horizon_months,
        r_unit=r_unit,
        tp1_price=tp1_px,
        tp1_p50_price=pick.tp_p50_price,
        tp2_r_price=tp2_px,
        tp2_p75_price=pick.tp_p75_price,
        triggers=thesis.triggers,
        notes=pick.notes,
    )
