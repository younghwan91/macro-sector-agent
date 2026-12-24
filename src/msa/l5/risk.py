"""리스크 입력 — 공분산 · ENB · 과거 유사 국면 낙폭 · 시나리오 손실 `L_i`.

## 공분산 `Σ` (`docs/07` §2.4 C1-(i)·C2)

문서는 "구성종목 수익률의 공분산(252일, Ledoit-Wolf 축소)" 이라고 적었다. 두 경로를 둔다.

1. **종목 수익률이 있으면** (`<inputs>/returns.csv`, date × ticker) 그것으로 표본 공분산을 만든다.
2. **없으면 테마 EW 지수의 월간 수익률**(L1 캐시 `state/cache/l1_panel_*.parquet`)로 테마 공분산을
   만들고, 종목은 자기 테마 지수에 β=1 로 사상한다: `Σ_stock = B Σ_theme Bᵀ + diag(σ²_idio)`.
   `σ_idio` 는 `picks.csv` 의 `idio_vol_ann` 이며 없으면 0 — 그러면 같은 테마의 종목은 상관 1 로
   들어간다. 스트레스 국면에서는 그것이 오히려 정직한 가정이고, 어느 경로를 썼는지는 진단에 적는다.

**축소: 상수상관(constant-correlation) 타깃, 강도 δ = 0.5 (선언값).**
Ledoit-Wolf(2004) 의 해석적 최적 강도를 쓰지 않는 이유는 둘이다 — sklearn 을 의존성에 넣지
않기로 했고, 표본(60개월)이 짧아 해석적 강도가 1 근방으로 튀는 일이 잦다. δ=0.5 는 "표본과 타깃을
반반 믿는다" 는 선언이며 탐색으로 얻은 값이 아니다 (`CLAUDE.md` §1).

룩백 **60개월** (선언): 사이클 논지의 horizon 6~18개월(`docs/09` §1) 을 서너 번 담는 최소 길이.
연율화는 월간 × 12.

## ENB (`docs/07` §2.4 C2 — 구속 아님, 리포트 지표)

```
Σ = V Λ Vᵀ,  y = Vᵀ w,  p_k = λ_k y_k² / (wᵀ Σ w),  ENB = exp(−Σ p_k log p_k)
```

`p₁·p₂·p₃` (내림차순 상위 3개) 를 함께 돌려준다. **임계는 없다** — `docs/07` §2.4 (b).

## 과거 유사 국면 최대 낙폭 (`L_i` 의 첫째 항) — "유사 국면" 의 선언

> **유사 국면 = 테마 EW 지수가 직전 고점 대비 −50% 에 처음 도달한 시점부터, 지수가 그 고점을
> 회복할 때까지의 구간.** 낙폭 50% 는 L1 이 테마를 스코어보드 상단에 올리는 바로 그 조건이며
> (`CLAUDE.md` §1 의 임계 예시 "낙폭 50%"), 이 포트가 진입하는 국면이 정확히 그 지점이다.
> 각 에피소드에서 재는 것은 **진입 시점(−50% 도달일) 가격 → 그 에피소드 안의 최저가** 의 손실이고,
> 에피소드들 중 **최대값**을 쓴다. 진행 중인 에피소드(아직 고점 미회복)도 포함한다 — 지금까지의
> 손실이 이미 관측값이기 때문이다. 에피소드가 하나도 없으면 이 항은 **없음**이다
> (0 으로 채우지 않는다).

탐색하지 않았다: 임계 −50% 와 "진입 후 추가 낙폭" 이라는 정의는 선언이다.

## 시나리오 손실 `L_i` (`docs/07` §2.4 C1-(ii))

```
L_i = max(과거 유사 국면 최대 낙폭, 사망 사례가 **지금 선 자리에서** 남긴 하락)
```

둘째 항은 `further_loss_from(사례 낙폭, 현재 낙폭) = max(0, 1 − (1−c)/(1−e))` 다. 예전의
`× 0.5`(`CASE_DEATH_FACTOR`)는 2026-08-28 에 **없앴다** (`docs/21`·`docs/22`) — 두 항의 기준점을
`current_drawdown` 하나로 맞추자 스케일을 맞추던 그 상수가 사라졌다.

두 항 **모두** 있어야 `L_i` 가 선다. 어느 한 항이라도 없으면 `L_i = None` 이고 사유가 남는다 —
특히 케이스가 없으면 C1-(ii) 는 그 테마를 **계산할 수 없다** (`docs/11` M6). 결과는 항상 두 항과
어느 쪽이 구속했는지를 함께 들고 다닌다.
"""

from __future__ import annotations

import glob
import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from msa.errors import RefusedInput
from msa.l5.inputs import CaseTable

log = logging.getLogger(__name__)

#: 선언값들 — 탐색하지 않는다 (`CLAUDE.md` §1)
COV_LOOKBACK_MONTHS = 60
#: 축소 계수의 **기본값** — `None` 이면 표본에서 추정한다 (Ledoit-Wolf 최적 축소).
#:
#: 2026-08-26 까지 이 값은 `0.5` 고정이었고 근거가 없었다. 원논문(Ledoit & Wolf, *Honey,
#: I Shrunk the Sample Covariance Matrix*, JPM 30(4), 2004)이 정면으로 반대한다:
#:
#:   "Any choice of δ strictly between 0 and 1 would yield a compromise between S and F.
#:    But this results in **infinitely many possibilities**. Intuitively, there is an 'optimal'
#:    shrinkage constant… **Appendix B derives a formula for estimating δ\*.**"
#:
#: 그 공식은 `δ̂* = max{0, min{κ̂/T, 1}}`, `κ = (π − ρ)/γ` 다 — **성과가 아니라 공분산
#: 추정오차(Frobenius 손실)를 최소화**하는 폐형 추정량이고, 표본에서 계산된다.
#: 따라서 이것을 쓰는 것은 `CLAUDE.md` §1 이 금지하는 "데이터에 맞춰 값을 고르는 것" 이
#: 아니다 — 파라미터 스윕이 아니라 **논문이 계산법을 고정해 준 통계량**이다.
SHRINK_DELTA: float | None = None
# `SIMILAR_REGIME_DD`(−50%)와 `CASE_DEATH_FACTOR`(0.5)는 2026-08-28 에 **없앴다.**
# 둘 다 근거가 없었고(`docs/21`·`docs/22`), 문헌은 사례 감액을 반대했다. 값을 고른 것이
# 아니라 **질문을 맞춰서** 사라졌다 — 두 항이 이제 같은 기준점(`current_drawdown`)에서
# "여기서부터 얼마나 더" 를 묻는다. `similar_regime_drawdown` 의 `threshold` 는 상수가
# 아니라 호출자가 넘기는 현재 낙폭이다.
MONTHS_PER_YEAR = 12

FArray = NDArray[np.float64]


class RiskInputError(RefusedInput, ValueError):
    """리스크 입력을 만들 수 없다."""


# ---------------------------------------------------------------- 테마 지수 (캐시)


def _latest_panel_path(cache_dir: Path) -> Path:
    """여러 지문이 있으면 가장 최근 수정본 (수정 시각 동률이면 이름 순).

    Args:
        cache_dir: L1 캐시 디렉터리.

    Returns:
        `l1_panel_*.parquet` 중 최신 경로.

    Raises:
        RiskInputError: 패널 캐시가 없을 때.
    """
    files = glob.glob(str(cache_dir / "l1_panel_*.parquet"))
    if not files:
        raise RiskInputError(
            f"L1 패널 캐시가 없다: {cache_dir}/l1_panel_*.parquet — 먼저 `msa scan` 을 돌려라"
        )
    return Path(max(files, key=lambda f: (Path(f).stat().st_mtime, f)))


def load_theme_ew_returns(
    cache_dir: Path | str, themes: Sequence[str] | None = None
) -> pd.DataFrame:
    """L1 패널 캐시에서 테마 EW **일별** 수익률 (date × theme) 을 읽는다.

    `themes` 를 주면 그 테마 행만 읽는다 (parquet 필터 — 94만 행 전체를 펼치지 않는다).

    Args:
        cache_dir: L1 캐시 디렉터리.
        themes: 읽을 테마 id. None 이면 전부.

    Returns:
        날짜 인덱스 × 테마 열의 일별 EW 수익률 프레임 (날짜 정렬).

    Raises:
        RiskInputError: 패널 캐시가 없을 때.
    """
    # `msa.l1.panel.load_cached_panel` 은 94만 행 전체를 읽는다 — 여기서는 후보 테마 행만 parquet
    # 필터로 읽는 것이 3~4배 빠르므로 최신 패널 경로만 찾고 읽기는 필터로 한다.
    p = _latest_panel_path(Path(cache_dir))
    filters = None if themes is None else [("theme", "in", list(themes))]
    frame = pd.read_parquet(p, columns=["ret_ew"], filters=filters)
    wide = frame["ret_ew"].unstack("theme").sort_index()
    wide.index = pd.to_datetime(wide.index)
    log.info("risk: 테마 EW 수익률 %s (%d일 × %d테마)", p.name, *wide.shape)
    return wide


def monthly_returns(daily: pd.DataFrame) -> pd.DataFrame:
    """일별 → 월말 복리 월간 수익률. 한 달 전부 NaN 이면 NaN 으로 남긴다 (0 으로 채우지 않는다).

    **월 중 결측일은 수익률 0 으로 곱한다.** 메운 일수는 `filled_gap_days` 가 센다.

    Args:
        daily: 날짜 인덱스 × 열의 일별 수익률.

    Returns:
        월말 인덱스의 월간 수익률 프레임.
    """
    has = daily.notna().resample("ME").sum() > 0
    comp = (1.0 + daily.fillna(0.0)).resample("ME").prod() - 1.0
    return comp.where(has)


def filled_gap_days(daily: pd.DataFrame) -> dict[str, int]:
    """`monthly_returns`·`index_level` 이 **수익률 0 으로 메운 일수**를 테마별로 센다.

    두 함수 모두 `fillna(0.0)` 으로 곱한다 — 월 전부가 NaN 인 달만 NaN 으로 남고, 월 중
    결측일은 "그날 안 움직였다" 로 들어간다. **동작은 그대로 둔다** (바꾸는 것은 새 결정이다,
    `CLAUDE.md` §1). 대신 몇 일을 메웠는지 세어 진단·계획서에 싣는다 (§2 "센 것만 말한다").

    첫 관측일 **이후**의 NaN 만 센다 — 그 앞은 `index_level` 이 NaN 으로 남기고
    `monthly_returns` 도 관측 0 인 달로 떨어뜨리므로 메운 것이 아니다.

    Args:
        daily: 날짜 인덱스 × 열의 일별 수익률.

    Returns:
        열 이름 → 메운 일수.
    """
    out: dict[str, int] = {}
    for col in daily.columns:
        s = daily[col]
        started = s.notna().cummax()
        out[str(col)] = int((started & s.isna()).sum())
    return out


def index_level(daily: pd.Series) -> pd.Series:
    """수익률 누적 지수 (시작 1.0). 첫 관측 전은 NaN.

    첫 관측 **뒤**의 결측일은 수익률 0 으로 메운다 — 이 지수가 `L_i` 의 "과거 유사 국면"
    낙폭을 만들므로, 메운 일수를 `filled_gap_days` 로 세어 계획서에 함께 적는다.

    Args:
        daily: 일별 수익률 시리즈.

    Returns:
        같은 인덱스의 누적 지수 시리즈.
    """
    lvl: pd.Series = (1.0 + daily.fillna(0.0)).cumprod()
    mask: pd.Series = daily.notna().cummax()
    return lvl.where(mask)


# ---------------------------------------------------------------- 축소 공분산


def optimal_shrinkage_delta(returns: FArray, sample: FArray) -> float:
    """Ledoit-Wolf (2004) 부록 B 의 `δ̂* = max{0, min{κ̂/T, 1}}`.

    `κ = (π − ρ)/γ` — `π` 는 표본 공분산의 점근 분산 합, `ρ` 는 표본과 타깃의 공분산,
    `γ` 는 타깃과의 Frobenius 거리. **성과가 아니라 추정오차를 최소화한다.**

    `T < 3` 이거나 `γ = 0`(이미 타깃과 같다)이면 `0.0` — 축소할 근거가 없다.

    Args:
        returns: T × n 관측 행렬 (결측 없는 행만).
        sample: n × n 표본 공분산.

    Returns:
        축소 계수 δ ∈ [0,1]. `n < 2` 여도 0.0.
    """
    x = np.asarray(returns, dtype=np.float64)
    t, n = x.shape
    if t < 3 or n < 2:
        return 0.0
    s = np.asarray(sample, dtype=np.float64)
    sd = np.sqrt(np.clip(np.diag(s), 0.0, None))
    with np.errstate(divide="ignore", invalid="ignore"):
        corr = s / np.outer(sd, sd)
    corr = np.where(np.isfinite(corr), corr, 0.0)
    off = ~np.eye(n, dtype=bool)
    rbar = float(corr[off].mean()) if off.any() else 0.0
    target = rbar * np.outer(sd, sd)
    np.fill_diagonal(target, np.diag(s))

    xc = x - x.mean(axis=0)
    # π̂ — Σ_ij Var(√T · s_ij) 의 표본 추정
    y2 = xc**2
    pi_mat = (y2.T @ y2) / t - 2.0 * (xc.T @ xc) / t * s + s**2
    pi_hat = float(pi_mat.sum())
    # ρ̂ — 대각 항 + 비대각 교차항 (상수상관 타깃의 경우)
    theta_ii = ((y2 * xc).T @ xc) / t - np.diag(s)[:, None] * s
    rho_diag = float(np.diag(pi_mat).sum())
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.outer(sd, 1.0 / sd)
    ratio = np.where(np.isfinite(ratio), ratio, 0.0)
    rho_off = float((rbar / 2.0 * (ratio * theta_ii.T + ratio.T * theta_ii))[off].sum())
    rho_hat = rho_diag + rho_off
    gamma_hat = float(((target - s) ** 2).sum())
    if gamma_hat <= 0.0:
        return 0.0
    kappa = (pi_hat - rho_hat) / gamma_hat
    return float(min(1.0, max(0.0, kappa / t)))


def shrink_constant_correlation(sample: FArray, delta: float = 0.5) -> FArray:
    """상수상관 타깃으로 축소: `Σ = (1−δ)·S + δ·F`, F_ij = r̄·σ_i·σ_j (i≠j), F_ii = S_ii.

    `delta` 는 호출자가 준다 — 기본값 0.5 는 **직접 부르는 테스트·비교용**이고, 운영 경로는
    `optimal_shrinkage_delta` 가 표본에서 추정한 값을 넘긴다 (`_shrunk_cov`).

    Args:
        sample: n × n 표본 공분산.
        delta: 축소 계수 δ ∈ [0,1].

    Returns:
        축소한 대칭 공분산 (n ≤ 1 이면 표본 그대로).

    Raises:
        ValueError: `delta` 가 [0,1] 밖일 때.
    """
    if not 0.0 <= delta <= 1.0:
        raise ValueError(f"delta 는 [0,1]: {delta}")
    s = np.asarray(sample, dtype=np.float64)
    n = s.shape[0]
    if n == 0:
        return s
    sd = np.sqrt(np.clip(np.diag(s), 0.0, None))
    if n == 1:
        return s.copy()
    with np.errstate(divide="ignore", invalid="ignore"):
        corr = s / np.outer(sd, sd)
    corr = np.where(np.isfinite(corr), corr, 0.0)
    off = corr[~np.eye(n, dtype=bool)]
    rbar = float(off.mean()) if off.size else 0.0
    target = rbar * np.outer(sd, sd)
    np.fill_diagonal(target, np.diag(s))
    out = (1.0 - delta) * s + delta * target
    return np.asarray((out + out.T) / 2.0, dtype=np.float64)


@dataclass(frozen=True)
class CovarianceResult:
    """`Σ` (연율) 와 그것이 어디서 왔는지.

    Attributes:
        sigma: n × n 연율 공분산.
        labels: 행·열 이름 (테마 또는 티커).
        source: `stock_returns` 또는 `theme_ew_monthly`.
        lookback_months: 룩백 길이 (종목 경로는 행 수).
        n_obs: 룩백 창의 관측 수.
        shrink_delta: 쓴 축소 계수.
        shrink_n_obs: δ 추정에 쓴 완전 관측 수. δ 를 호출자가 줬으면 None.
        window: 룩백 창의 (첫날, 끝날).
        notes: 진단 메모.
    """

    sigma: FArray  # n × n, annualized
    labels: tuple[str, ...]
    source: str  # "stock_returns" | "theme_ew_monthly"
    lookback_months: int
    n_obs: int
    shrink_delta: float
    #: `δ̂ = κ̂/T` 의 T — **표본 공분산의 관측 수와 다르다.** 표본 공분산은 쌍별 완전
    #: (`min_periods`) 인데 δ 추정은 행 전체가 채워진 달만 쓴다. 시작월이 어긋난 테마가
    #: 섞이면 T 가 `n_obs` 보다 훨씬 작아 δ 가 1 로 붙고 Σ 가 상수상관 타깃으로 무너진다
    #: (2026-08-26 코드 리뷰). δ 를 호출자가 준 경우 `None`.
    shrink_n_obs: int | None = None
    window: tuple[str, str] = ("", "")
    notes: tuple[str, ...] = ()


def _shrunk_cov(
    frame: pd.DataFrame,
    cols: Sequence[str],
    *,
    asof: pd.Timestamp | None,
    lookback: int,
    min_len: int,
    min_periods: int,
    ppy: int,
    shrink_delta: float | None,
    source: str,
    notes: tuple[str, ...],
    unit: str,
    pair_unit: str,
    missing_what: str,
    obs_what: str,
    obs_unit: str,
    thin_fmt: str,
) -> CovarianceResult:
    """룩백 창 → 표본 공분산 → 상수상관 축소 → 연율. 테마/종목 두 경로의 공통 몸통.

    관측이 절반 미만인 열은 예외 — 조용히 0 분산으로 들어가는 것보다 낫다. 문구 인자들은 두
    경로의 기존 오류 메시지를 그대로 두기 위한 것이다.

    Args:
        frame: 날짜 인덱스 × 열의 수익률.
        cols: 쓸 열 (순서가 결과 순서다).
        asof: 이 날짜 이후 행은 보지 않는다. None 이면 끝까지.
        lookback: 룩백 행 수.
        min_len: 최소 관측 행 수.
        min_periods: 쌍별 공분산의 최소 겹침 관측 수.
        ppy: 연율화 배수 (연간 기간 수).
        shrink_delta: 축소 계수. None 이면 Ledoit-Wolf 로 추정한다.
        source: 결과의 `source` 표기.
        notes: 결과에 붙일 메모.
        unit: 오류 문구의 열 단위 이름.
        pair_unit: 오류 문구의 쌍 단위 이름.
        missing_what: 열이 없을 때의 문구.
        obs_what: 관측 부족 문구.
        obs_unit: 관측 단위.
        thin_fmt: 관측이 절반 미만인 열의 문구 (`{n}`·`{thin}`).

    Returns:
        연율 축소 공분산과 진단.

    Raises:
        RiskInputError: 열이 없거나, 관측이 `min_len` 미만이거나, 관측이 절반 미만인 열이
            있거나, 표본 공분산에 NaN 이 남을 때.
    """
    missing = [c for c in cols if c not in frame.columns]
    if missing:
        raise RiskInputError(f"{missing_what} 없는 {unit}: {missing}")
    m = frame[list(cols)]
    if asof is not None:
        m = m.loc[: pd.Timestamp(asof)]
    m = m.tail(lookback)
    if len(m) < min_len:
        raise RiskInputError(
            f"{obs_what} {len(m)}{obs_unit} — {min_len} 미만으로는 공분산을 만들지 않는다"
        )
    thin = [c for c in cols if m[c].notna().sum() < len(m) / 2]
    if thin:
        raise RiskInputError(thin_fmt.format(n=len(m), thin=thin))
    sample = np.asarray(m.cov(min_periods=min_periods).to_numpy(), dtype=np.float64)
    if not np.all(np.isfinite(sample)):
        raise RiskInputError(f"표본 공분산에 NaN — {pair_unit} 쌍의 겹치는 관측이 부족하다")
    # `shrink_delta=None` 이면 **표본에서 추정**한다 (Ledoit-Wolf 부록 B). 호출자가 값을 주면
    # 그것을 쓴다 — 비교·재현용 경로다.
    shrink_n_obs: int | None = None
    if shrink_delta is None:
        complete = m.dropna()
        shrink_n_obs = len(complete)
        obs = np.asarray(complete.to_numpy(), dtype=np.float64)
        shrink_delta = optimal_shrinkage_delta(obs, sample)
        notes = (
            *notes,
            f"축소 계수 δ={shrink_delta:.3f} 는 표본에서 추정했다 (Ledoit-Wolf 2004 부록 B) — "
            f"T={shrink_n_obs} (행 전체가 채워진 달; 표본 공분산은 쌍별 {len(m)}달)",
        )
        if shrink_n_obs < min_len:
            notes = (
                *notes,
                f"⚠ δ 추정에 쓴 T={shrink_n_obs} 가 {min_len} 미만이다 — 시작월이 어긋난 "
                f"{pair_unit} 가 섞였다. δ 가 과하게 커져 Σ 가 상수상관 타깃 쪽으로 눌린다. "
                "Σ 는 그대로 쓰되 이 사실을 보고 판단하라.",
            )
    sigma = shrink_constant_correlation(sample, shrink_delta) * ppy
    return CovarianceResult(
        sigma=sigma,
        labels=tuple(cols),
        source=source,
        lookback_months=lookback,
        n_obs=len(m),
        shrink_delta=shrink_delta,
        shrink_n_obs=shrink_n_obs,
        window=(str(m.index[0].date()), str(m.index[-1].date())),
        notes=notes,
    )


def theme_covariance(
    monthly: pd.DataFrame,
    themes: Sequence[str],
    *,
    asof: pd.Timestamp | None = None,
    lookback_months: int = COV_LOOKBACK_MONTHS,
    shrink_delta: float | None = SHRINK_DELTA,
) -> CovarianceResult:
    """테마 EW 월간 수익률에서 연율 축소 공분산. 룩백 안에 관측이 절반 미만인 테마는 예외 —
    조용히 0 분산으로 들어가는 것보다 낫다.

    Args:
        monthly: 월말 인덱스 × 테마의 월간 수익률.
        themes: 쓸 테마 id.
        asof: 이 날짜 이후 행은 보지 않는다.
        lookback_months: 룩백 개월 수.
        shrink_delta: 축소 계수. None 이면 표본에서 추정한다.

    Returns:
        연율 축소 공분산 (최소 12개월, 쌍별 최소 6개월 겹침).

    Raises:
        RiskInputError: 테마가 없거나 관측이 부족할 때.
    """
    return _shrunk_cov(
        monthly,
        themes,
        asof=asof,
        lookback=lookback_months,
        min_len=12,
        min_periods=6,
        ppy=MONTHS_PER_YEAR,
        shrink_delta=shrink_delta,
        source="theme_ew_monthly",
        notes=(),
        unit="테마",
        pair_unit="테마",
        missing_what="테마 수익률에",
        obs_what="월간 관측",
        obs_unit="개",
        thin_fmt="룩백 {n}개월 중 관측이 절반 미만인 테마: {thin}",
    )


def stock_covariance_from_returns(
    returns: pd.DataFrame,
    tickers: Sequence[str],
    *,
    asof: pd.Timestamp | None = None,
    lookback_rows: int = 252,
    periods_per_year: int = 252,
    shrink_delta: float | None = SHRINK_DELTA,
) -> CovarianceResult:
    """종목 수익률(date × ticker) 에서 연율 축소 공분산 — `returns.csv` 경로.

    Args:
        returns: 날짜 인덱스 × 티커의 수익률.
        tickers: 쓸 티커.
        asof: 이 날짜 이후 행은 보지 않는다.
        lookback_rows: 룩백 행 수.
        periods_per_year: 연율화 배수.
        shrink_delta: 축소 계수. None 이면 표본에서 추정한다.

    Returns:
        연율 축소 공분산 (최소 60행, 쌍별 최소 30행 겹침).

    Raises:
        RiskInputError: 티커가 없거나 관측이 부족할 때.
    """
    return _shrunk_cov(
        returns,
        tickers,
        asof=asof,
        lookback=lookback_rows,
        min_len=60,
        min_periods=30,
        ppy=periods_per_year,
        shrink_delta=shrink_delta,
        source="stock_returns",
        notes=("룩백 단위는 행(일)이다",),
        unit="티커",
        pair_unit="종목",
        missing_what="returns 에",
        obs_what="종목 수익률 관측",
        obs_unit="행",
        thin_fmt="룩백 안 관측이 절반 미만인 티커: {thin}",
    )


def map_theme_cov_to_stocks(
    theme_cov: CovarianceResult,
    stock_themes: Sequence[str],
    idio_vol_ann: Sequence[float | None],
    labels: Sequence[str],
) -> CovarianceResult:
    """`Σ_stock = B Σ_theme Bᵀ + diag(σ²_idio)`, B = 종목→테마 지시행렬 (β=1).

    Args:
        theme_cov: 테마 공분산.
        stock_themes: 종목별 테마 id.
        idio_vol_ann: 종목별 고유 연 변동성. None·0 이면 고유분산 0.
        labels: 결과 행·열 이름 (티커).

    Returns:
        종목 공분산. 메모에 고유분산을 지정한 종목 수를 적는다.

    Raises:
        RiskInputError: 테마 공분산에 없는 테마가 있을 때.
    """
    idx = {t: i for i, t in enumerate(theme_cov.labels)}
    n = len(stock_themes)
    b = np.zeros((n, len(theme_cov.labels)), dtype=np.float64)
    for i, t in enumerate(stock_themes):
        if t not in idx:
            raise RiskInputError(f"테마 공분산에 없는 테마: {t}")
        b[i, idx[t]] = 1.0
    idio = np.array([(v or 0.0) ** 2 for v in idio_vol_ann], dtype=np.float64)
    sigma = b @ theme_cov.sigma @ b.T + np.diag(idio)
    n_idio = int(sum(1 for v in idio_vol_ann if v))
    return CovarianceResult(
        sigma=np.asarray((sigma + sigma.T) / 2.0, dtype=np.float64),
        labels=tuple(labels),
        source=theme_cov.source,
        lookback_months=theme_cov.lookback_months,
        n_obs=theme_cov.n_obs,
        shrink_delta=theme_cov.shrink_delta,
        window=theme_cov.window,
        notes=(
            *theme_cov.notes,
            f"종목은 자기 테마 지수에 β=1 로 사상 · 고유분산 지정 {n_idio}/{n} 종목",
        ),
    )


# ---------------------------------------------------------------- ENB


@dataclass(frozen=True)
class ENBResult:
    """분산 엔트로피 ENB 와 상위 고유팩터 리스크 기여.

    Attributes:
        enb: 유효 베팅 수 `exp(엔트로피)`. 포지션이 없으면 0.
        p_top3: 상위 3 고유팩터의 리스크 기여 비율 (모자라면 0).
        n_factors: 양의 고윳값 수.
        port_var: 포트 분산 `wᵀΣw`.
    """

    enb: float
    p_top3: tuple[float, float, float]
    n_factors: int
    port_var: float

    def as_dict(self) -> dict[str, object]:
        """필드 전부를 dict 로 (`dataclasses.asdict`).

        Returns:
            진단 JSON 용 dict.
        """
        return asdict(self)


def effective_number_of_bets(sigma: FArray, w: FArray) -> ENBResult:
    """분산 엔트로피 ENB 와 상위 3 고유팩터 리스크 기여. `wᵀΣw = 0` 이면 ENB=0 (포지션 없음).

    Args:
        sigma: n × n 공분산.
        w: 비중 벡터.

    Returns:
        ENB 와 상위 3 팩터 기여.
    """
    s = np.asarray(sigma, dtype=np.float64)
    ww = np.asarray(w, dtype=np.float64)
    var = float(ww @ s @ ww)
    if var <= 1e-16:
        return ENBResult(enb=0.0, p_top3=(0.0, 0.0, 0.0), n_factors=0, port_var=0.0)
    lam, vec = np.linalg.eigh(s)
    lam = np.clip(lam, 0.0, None)
    y = vec.T @ ww
    p = lam * y**2 / var
    p = np.clip(p, 0.0, None)
    p = p / p.sum()
    nz = p[p > 1e-12]
    ent = float(-(nz * np.log(nz)).sum())
    top = [*sorted(p.tolist(), reverse=True), 0.0, 0.0, 0.0]
    return ENBResult(
        enb=float(np.exp(ent)),
        p_top3=(float(top[0]), float(top[1]), float(top[2])),
        n_factors=int((lam > 1e-12).sum()),
        port_var=var,
    )


# ---------------------------------------------------------------- 과거 유사 국면 낙폭


@dataclass(frozen=True)
class RegimeEpisode:
    """유사 국면 에피소드 하나 — 문턱 낙폭 최초 도달부터 고점 회복 직전까지.

    Attributes:
        entry_date: 문턱 최초 도달일.
        trough_date: 에피소드 안 저점일.
        loss_from_entry: 진입 이후 최대 추가 손실 `1 − 저점/진입` (양수 비율).
        ongoing: 이력 끝까지 회복하지 못했는가.
    """

    entry_date: str  # −50% 최초 도달일
    trough_date: str
    loss_from_entry: float  # 1 − min/entry  (양수 비율)
    ongoing: bool


@dataclass(frozen=True)
class HistoricalDrawdown:
    """테마 지수의 과거 유사 국면 에피소드와 최대 추가 손실.

    Attributes:
        theme: 테마 id.
        threshold: 에피소드 문턱 낙폭 (양수 비율) — 호출자가 준 현재 낙폭.
        max_loss: 에피소드 중 가장 큰 추가 손실. 에피소드가 없으면 None.
        episodes: 에피소드들 (시간순).
        history: 이력의 (첫날, 끝날). 이력이 없으면 None.
    """

    theme: str
    threshold: float
    max_loss: float | None  # 에피소드가 없으면 None
    episodes: tuple[RegimeEpisode, ...]
    history: tuple[str, str] | None

    def as_dict(self) -> dict[str, object]:
        """진단 JSON 용 dict — `theme` 는 빼고 에피소드 수를 더한다.

        Returns:
            `threshold`·`max_loss`·`n_episodes`·`episodes`·`history`.
        """
        return {
            "threshold": self.threshold,
            "max_loss": self.max_loss,
            "n_episodes": len(self.episodes),
            "episodes": [asdict(e) for e in self.episodes],
            "history": list(self.history) if self.history else None,
        }


def current_drawdown(level: pd.Series) -> float | None:
    """지금 이 테마가 **누적 고점 대비 어디에 서 있는가** (0.45 = −45%). 이력이 없으면 None.

    이것이 `scenario_loss` 두 항의 **공통 기준점**이다. 예전에는 두 항이 서로 다른 질문에
    답했다 — 하나는 "−50% 에서 더 빠진 폭"(조건부), 다른 하나는 "고점 대비 총 낙폭"(무조건).
    단위가 다른 둘을 `max` 로 묶느라 한쪽에 0.5 를 곱해 스케일을 맞췄고, 그 0.5 와 그
    −50% 가 각각 근거 없는 상수였다 (`docs/21`·`docs/22`). 기준점을 하나로 하면 둘 다
    사라진다 — **값을 고르는 것이 아니라 질문을 맞추는 것이다** (`CLAUDE.md` §1).

    Args:
        level: 누적 지수 수준 시리즈 (NaN 은 버린다).

    Returns:
        누적 고점 대비 현재 낙폭 (양수 비율). 이력이 없거나 고점이 0 이하면 None.
    """
    x = level.dropna()
    if x.empty:
        return None
    px = x.to_numpy(dtype=np.float64)
    peak = float(np.maximum.accumulate(px)[-1])
    if not peak > 0:
        return None
    return float(1.0 - px[-1] / peak)


def further_loss_from(case_drawdown: float, entry_drawdown: float) -> float:
    """사례가 바닥까지 갔을 때, **우리가 선 자리에서** 남은 하락폭.

    고점 100 · 사례 저점 `100(1−c)` · 우리 진입 `100(1−e)` 이면 남은 하락은
    `1 − (1−c)/(1−e)` 다. 산술이지 파라미터가 아니다.

    - `e = 0` (고점): 사례 낙폭 그대로 — 맞다.
    - `e ≥ c` (이미 사례 저점보다 아래): 0 으로 자른다. **사례가 더 내려갈 근거가 아니다.**
      음수를 돌려주면 "여기서 오른다" 는 예측이 되는데, 이 함수는 손실 추정이지 예측이 아니다.

    Args:
        case_drawdown: 사례의 고점→저점 낙폭 c (양수 비율).
        entry_drawdown: 지금 고점 대비 낙폭 e (양수 비율).

    Returns:
        남은 하락폭 (≥ 0). 전손 사례(c = 1)는 1.0. e 가 [0,1) 밖이거나 c 가 [0,1] 밖이면 0.0.
    """
    if not 0.0 <= entry_drawdown < 1.0 or not 0.0 <= case_drawdown <= 1.0:
        return 0.0
    return max(0.0, 1.0 - (1.0 - case_drawdown) / (1.0 - entry_drawdown))


def similar_regime_drawdown(
    level: pd.Series, *, theme: str = "", threshold: float
) -> HistoricalDrawdown:
    """테마 지수 수준 시계열에서 "유사 국면" 에피소드를 찾고 진입 후 최대 추가 손실을 잰다.

    에피소드 = 누적고점 대비 `−threshold` 최초 도달 → 고점 회복(낙폭 0) 직전까지.

    Args:
        level: 테마 누적 지수 수준 (NaN 은 버린다).
        theme: 결과에 적을 테마 id.
        threshold: 에피소드 문턱 낙폭 (양수 비율) — 호출자가 현재 낙폭을 넘긴다.

    Returns:
        에피소드와 최대 추가 손실. 이력이 없으면 `history=None` 인 빈 결과.
    """
    s = level.dropna()
    if s.empty:
        return HistoricalDrawdown(theme, threshold, None, (), None)
    px = s.to_numpy(dtype=np.float64)
    dates = s.index
    peak = np.maximum.accumulate(px)
    dd = px / peak - 1.0
    n = len(px)
    recover = np.flatnonzero(dd >= 0.0)  # 고점 회복(낙폭 0) 시점들 — 에피소드는 여기서 끝난다
    episodes: list[RegimeEpisode] = []
    i = 0
    while True:
        hits = np.flatnonzero(dd[i:] <= -threshold)
        if hits.size == 0:
            break
        i = i + int(hits[0])  # 진입 = −threshold 최초 도달
        nxt = recover[np.searchsorted(recover, i, side="right") :]
        j = int(nxt[0]) if nxt.size else n  # 첫 회복 시점 (없으면 진행 중)
        trough_j = i + int(np.argmin(px[i:j]))
        episodes.append(
            RegimeEpisode(
                entry_date=str(pd.Timestamp(dates[i]).date()),
                trough_date=str(pd.Timestamp(dates[trough_j]).date()),
                loss_from_entry=float(1.0 - px[trough_j] / px[i]),
                ongoing=j >= n,
            )
        )
        i = j
        if i >= n:
            break
    mx = max((e.loss_from_entry for e in episodes), default=None)
    return HistoricalDrawdown(
        theme=theme,
        threshold=threshold,
        max_loss=mx,
        episodes=tuple(episodes),
        history=(str(pd.Timestamp(dates[0]).date()), str(pd.Timestamp(dates[-1]).date())),
    )


# ---------------------------------------------------------------- 시나리오 손실 L_i


@dataclass(frozen=True)
class ScenarioLoss:
    """테마 하나의 `L_i` 와 그 두 항. 계획서는 `value` 하나만 찍지 않는다 (`docs/07` §2.4).

    Attributes:
        theme: 테마 id.
        hist_term: 과거 유사 국면 최대 추가 손실.
        case_raw: 사망 사례의 고점→저점 낙폭 (원값).
        entry_drawdown: 두 항의 공통 기준점 — 현재 고점 대비 낙폭.
        case_term: 사례의 남은 하락 `further_loss_from(case_raw, entry_drawdown)`.
        case_id: 쓴 사례 id.
        value: `L_i = max(hist_term, case_term)` — 둘 다 있을 때만.
        binding: 이긴 항 (`hist`·`case`). 값이 없으면 None.
        reasons: 못 만든 이유와 버린 케이스 사유.
    """

    theme: str
    hist_term: float | None  # 과거 유사 국면 최대 낙폭
    case_raw: float | None  # 사망 사례의 고점→저점 낙폭 (원값)
    #: 두 항의 **공통 기준점** — 지금 고점 대비 어디에 서 있는가. 예전 `case_factor`(0.5)를
    #: 대신한다: 사례를 임의로 깎는 것이 아니라 **여기서부터 남은 하락**을 잰다.
    entry_drawdown: float | None
    case_term: float | None  # further_loss_from(case_raw, entry_drawdown)
    case_id: str | None
    value: float | None  # max(hist, case_term) — 둘 다 있을 때만
    binding: str | None  # "hist" | "case" | None
    reasons: tuple[str, ...] = field(default_factory=tuple)  # 못 만든 이유 · 버린 케이스 사유

    @property
    def computable(self) -> bool:
        """`L_i` 값이 만들어졌는지 (두 항이 다 있었는지) 여부."""
        return self.value is not None

    def as_dict(self) -> dict[str, object]:
        """필드 전부를 dict 로 (`dataclasses.asdict`).

        Returns:
            진단 JSON 용 dict.
        """
        return asdict(self)


def scenario_loss(
    theme: str,
    *,
    cluster: str | None,
    hist: HistoricalDrawdown | None,
    cases: CaseTable,
    entry_drawdown: float | None = None,
) -> ScenarioLoss:
    """`L_i = max(과거 유사 국면 추가 손실, 사망 사례의 **여기서부터** 남은 하락)`.

    **두 항이 같은 질문에 답한다** (2026-08-28, `docs/21`·`docs/22` 결정). 기준점은 하나 —
    `entry_drawdown`, 즉 지금 이 테마가 고점 대비 어디에 서 있는가.

    예전에는 달랐다. `hist` 는 "−50% 에서 더 빠진 폭"(조건부)이고 `case` 는 "고점 대비 총
    낙폭"(무조건)이었다. 단위가 다른 둘을 `max` 로 묶느라 사례 쪽에 0.5 를 곱해 스케일을
    맞췄다 — 그 0.5(`CASE_DEATH_FACTOR`)와 그 −50%(`SIMILAR_REGIME_DD`)가 각각 근거 없는
    상수였고, 문헌은 감액을 반대했다. **기준점을 맞추자 둘 다 사라졌다.**

    `entry_drawdown` 이 없으면 사례 항을 만들지 않는다 — 어디서부터인지 모르면 "여기서부터
    얼마" 를 말할 수 없다. 조용히 고점 기준으로 대체하지 않는다 (`CLAUDE.md` §2).

    맞는 케이스가 여럿이면 낙폭이 가장 큰 사용 가능 행을 쓴다.

    Args:
        theme: 테마 id.
        cluster: 테마의 상관 군집 (케이스 매칭을 넓힌다).
        hist: 과거 유사 국면 결과. None 이면 이력 없음.
        cases: 케이스 스터디 표.
        entry_drawdown: 현재 고점 대비 낙폭. None 이면 사례 항을 만들지 않는다.

    Returns:
        두 항과 `L_i`, 못 만든 사유.
    """
    reasons: list[str] = []
    hist_term: float | None = None
    if hist is None or hist.history is None:
        reasons.append("과거 유사 국면: 테마 지수 이력 없음")
    elif hist.max_loss is None:
        reasons.append(
            f"과거 유사 국면: 이력 {hist.history[0]}~{hist.history[1]} 에 "
            f"−{hist.threshold:.0%} 에피소드 없음"
        )
    else:
        hist_term = hist.max_loss

    case_raw: float | None = None
    case_id: str | None = None
    if not cases.exists:
        reasons.append(
            "케이스 스터디 표 없음 (state/cases/cases.yaml) — 사망 사례 낙폭을 만들 수 없다"
        )
    else:
        matched = cases.for_theme(theme, cluster)
        usable = [c for c in matched if c.usable_for_loss]
        for c in matched:
            r = c.unusable_reason()
            if r:
                reasons.append(f"케이스 제외 — {r}")
        if not matched:
            reasons.append(f"케이스 스터디: 테마 {theme} (클러스터 {cluster}) 에 해당하는 행 없음")
        elif not usable:
            reasons.append(
                "케이스 스터디: 해당 행은 있으나 L_i 에 쓸 수 있는 사망·검증·출처 행이 없음"
            )
        else:
            best = max(usable, key=lambda c: c.drawdown_peak_to_trough or 0.0)
            case_raw = best.drawdown_peak_to_trough
            case_id = best.id
    if case_raw is None:
        case_term = None
    elif entry_drawdown is None:
        case_term = None
        reasons.append(
            "사례 항 없음 — 현재 낙폭을 모른다 (테마 지수 이력 없음). 어디서부터인지 "
            "모르면 '여기서부터 얼마' 를 말할 수 없다"
        )
    else:
        case_term = further_loss_from(case_raw, entry_drawdown)
        if case_term == 0.0:
            reasons.append(
                f"사례 항 0 — 이미 사례 저점(−{case_raw:.0%})보다 아래에 있다 "
                f"(현재 −{entry_drawdown:.0%}). 사례가 더 내려갈 근거가 아니다"
            )

    value: float | None = None
    binding: str | None = None
    if hist_term is not None and case_term is not None:
        if hist_term >= case_term:
            value, binding = hist_term, "hist"
        else:
            value, binding = case_term, "case"
    return ScenarioLoss(
        theme=theme,
        hist_term=hist_term,
        case_raw=case_raw,
        entry_drawdown=entry_drawdown,
        case_term=case_term,
        case_id=case_id,
        value=value,
        binding=binding,
        reasons=tuple(reasons),
    )


def scenario_losses_for_themes(
    themes: Sequence[str],
    *,
    clusters: Mapping[str, str | None],
    daily_ew: pd.DataFrame | None,
    cases: CaseTable,
    asof: pd.Timestamp | None = None,
) -> dict[str, ScenarioLoss]:
    """테마 목록 전부에 대해 `L_i` 를 만든다. 지수 이력이 없는 테마도 **항목은 남긴다** (사유).

    Args:
        themes: 테마 id 목록.
        clusters: 테마 → 상관 군집.
        daily_ew: 날짜 × 테마의 일별 EW 수익률. None 이면 지수 이력 없음.
        cases: 케이스 스터디 표.
        asof: 이 날짜 이후 수익률은 보지 않는다.

    Returns:
        테마 → 시나리오 손실 (모든 테마에 항목이 있다).
    """
    out: dict[str, ScenarioLoss] = {}
    for t in themes:
        hist: HistoricalDrawdown | None = None
        entry_dd: float | None = None
        if daily_ew is not None and t in daily_ew.columns:
            ser = daily_ew[t]
            if asof is not None:
                ser = ser.loc[: pd.Timestamp(asof)]
            level = index_level(ser)
            entry_dd = current_drawdown(level)
            # 유사 국면의 조건점도 **지금 우리가 선 자리**다 — 임의의 −50% 가 아니다.
            # `entry_dd is None`(이력 없음)과 `0.0`(지금이 고점)은 다른 사실이다. 예전 코드는
            # `entry_dd or 0.0` 으로 둘을 같은 0.0 으로 뭉갰고, 이력이 없어도 threshold=0 인
            # 에피소드 탐색이 돌아 `max_loss` 가 나왔다. 이력이 없으면 hist 를 만들지 않는다 —
            # `scenario_loss` 가 "테마 지수 이력 없음" 사유를 남긴다 (`CLAUDE.md` §2).
            if entry_dd is not None:
                hist = similar_regime_drawdown(level, theme=t, threshold=entry_dd)
        out[t] = scenario_loss(
            t, cluster=clusters.get(t), hist=hist, cases=cases, entry_drawdown=entry_dd
        )
    return out
