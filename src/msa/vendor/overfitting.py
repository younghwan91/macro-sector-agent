"""과최적화 정산 (DSR · PBO) — `portfolio-research` 에서 벤더링.

출처: https://github.com/younghwan91/portfolio-research
파일: src/opt_portfolio/factor/research/overfitting.py
커밋: b0e06e1f114cb6365b4112447c796ad93c31e041 (해당 파일의 마지막 변경 커밋; HEAD 8aef4e4e)
복사: 2026-08-23 (M3.5). 함수 본문은 원본 그대로다. 바꾼 것은 이 머리말과 `scipy` 의존
(pyproject 에 추가)뿐이다. 상류 변경을 자동 반영하지 않는다 (`docs/08-data-contract.md` §5).
성능 최적화 2026-08-23: 본문과 수학 동일, 결과 동일(부동소수 반올림 제외) — CSCV 루프를 블록별
합·제곱합으로 바꿔 조합마다 행렬을 다시 자르지 않는다 (`probability_of_backtest_overfitting`).

이 저장소에서의 용법 (`src/msa/l1/backtest.py`):
- `deflated_sharpe_ratio` 의 `returns` 에는 **전략 수익률이 아니라** 월별 rank-IC 시계열 또는
  상위 K−하위 K 스프레드 시계열을 넣는다. 재는 것은 "그 통계량의 평균이 0 보다 큰가" 이지
  전략의 Sharpe 가 아니다 (`CLAUDE.md` §7).
- `n_trials` 는 `backtest.py` 의 `TRIALS` 계산 규칙으로 **세어서** 넘긴다
  (`docs/10-validation.md` §2.2 "세지 않은 시도는 없는 시도가 아니다").
- PBO 의 `trial_returns` 열은 스코어 변형(복합 + 블록 단독 6) 의 월별 스프레드다. S=16 블록.

---- 이하 원본 ----

과최적화 정산 — Deflated Sharpe Ratio, PBO (CSCV)

이 모듈이 이 레포의 '양심'이다. 136개 팩터 × 파라미터 공간을 탐색하면
순수한 노이즈에서도 Sharpe 2 가 나온다. 여기의 두 도구가 그걸 정산한다.

- **DSR** (Bailey & López de Prado 2014): N 번 시도했을 때 노이즈만으로
  기대되는 최대 Sharpe(SR₀)를 빼고, 수익률의 왜도·첨도까지 반영해
  "진짜 알파일 확률"을 돌려준다.
- **PBO** (Bailey et al. 2015, CSCV): 표본을 블록으로 쪼개 조합적으로
  IS/OOS 를 뒤집으며, IS 최고 전략이 OOS 에서 중앙값 미만으로 떨어지는
  빈도를 잰다. PBO > 0.5 면 선택 과정 자체가 노이즈 피팅이라는 뜻이다.

퀀트 관점:
- 파라미터 최적화(PO)는 반드시 이 모듈을 통과한 결과만 신뢰한다.
  optimize/ 레이어는 모든 시도를 기록해 n_trials 를 여기로 넘긴다.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np
import pandas as pd
from scipy import stats

#: Euler–Mascheroni 상수 — 최대값 기댓값 근사에 사용
_EULER_GAMMA = 0.5772156649015329


def expected_max_sharpe(n_trials: int, sr_var: float) -> float:
    """
    N 번의 독립 시도에서 노이즈만으로 기대되는 최대 Sharpe (기간 단위).

        SR₀ = √V[SR] · [(1−γ)·Φ⁻¹(1−1/N) + γ·Φ⁻¹(1−1/(N·e))]

    Args:
        n_trials: 시도 횟수 (탐색한 파라미터 조합 수)
        sr_var: 시도들 간 Sharpe 의 분산 (기간 단위)

    Returns:
        기대 최대 Sharpe SR₀ (기간 단위). `n_trials <= 1` 이거나 `sr_var <= 0` 이면 0.0.
    """
    if n_trials <= 1 or sr_var <= 0:
        return 0.0
    n = float(n_trials)
    z1 = stats.norm.ppf(1.0 - 1.0 / n)
    z2 = stats.norm.ppf(1.0 - 1.0 / (n * np.e))
    return float(np.sqrt(sr_var) * ((1.0 - _EULER_GAMMA) * z1 + _EULER_GAMMA * z2))


def deflated_sharpe_ratio(
    returns: pd.Series,
    n_trials: int,
    sr_var_across_trials: float | None = None,
) -> float:
    """
    선택된 전략이 '진짜'일 확률 (0..1).

    Args:
        returns: 선택된 전략의 기간 수익률 (일별이면 일별 그대로 — 연율화 금지.
            공식의 왜도/첨도 보정이 기간 단위 SR 을 전제한다)
        n_trials: 이 전략을 고르기까지 탐색한 총 조합 수
        sr_var_across_trials: 시도들 간 SR 분산. 미지정 시 보수적으로
            선택 전략 SR 분산의 추정치(1/T)를 사용

    Returns:
        DSR ∈ [0,1]. 0.95 이상이면 다중검정을 감안해도 유의.
        결측을 뺀 관측이 10개 미만이거나 표준편차가 0 이면 NaN.
    """
    r = returns.dropna()
    t_obs = len(r)
    if t_obs < 10 or r.std(ddof=1) == 0:
        return np.nan

    sr = float(r.mean() / r.std(ddof=1))
    skew = float(stats.skew(r))
    kurt = float(stats.kurtosis(r, fisher=False))

    if sr_var_across_trials is None:
        sr_var_across_trials = (1.0 + 0.5 * sr**2) / t_obs

    sr0 = expected_max_sharpe(n_trials, sr_var_across_trials)
    denom = np.sqrt(max(1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr**2, 1e-12))
    z = (sr - sr0) * np.sqrt(t_obs - 1) / denom
    return float(stats.norm.cdf(z))


# ------------------------------------------------------------------ PBO (CSCV)


@dataclass(frozen=True)
class PBOResult:
    """CSCV 로 낸 PBO 추정 결과.

    Attributes:
        pbo: IS 최적 전략의 OOS 순위가 중앙값 미만인 조합의 비율 (0..1).
        logits: 조합별 로짓 λ = ln(ω/(1−ω)). 음수면 OOS 중앙값 미만.
        n_splits: 실제로 평가한 IS/OOS 조합 수.
        oos_sharpe_of_is_best: 조합별 IS 최적 전략의 OOS Sharpe (기간 단위).
    """

    pbo: float  # OOS 순위가 중앙값 미만인 빈도
    logits: np.ndarray  # 조합별 λ = ln(ω/(1−ω))
    n_splits: int
    oos_sharpe_of_is_best: np.ndarray  # IS 최적 전략의 OOS Sharpe 분포

    @property
    def is_overfit(self) -> bool:
        """PBO 가 0.5 를 넘으면 True — 선택 과정이 노이즈 피팅이라는 뜻."""
        return self.pbo > 0.5


def probability_of_backtest_overfitting(
    trial_returns: pd.DataFrame,
    n_blocks: int = 10,
    max_splits: int = 252,
    seed: int = 0,
) -> PBOResult:
    """
    CSCV 로 백테스트 과적합 확률을 추정한다.

    Args:
        trial_returns: (기간 × 전략구성) — 탐색한 각 파라미터 조합의
            수익률 시계열. optimize/ 레이어가 자동으로 쌓아준다.
        n_blocks: 시계열을 자를 블록 수 (짝수). 블록 단위로 자르는 이유는
            일별 셔플이 자기상관을 파괴해 PBO 를 과소평가하기 때문.
        max_splits: 평가할 IS/OOS 조합 수 상한 (C(10,5)=252 는 전수)
        seed: 조합 수가 `max_splits` 를 넘을 때 표본을 뽑는 난수 시드.

    구현 노트: 각 조합에서 IS Sharpe 최댓값 전략을 뽑고, 그 전략의
    OOS 상대순위 ω 를 구한다. ω < 0.5 (중앙값 미만) 빈도가 PBO.
    전부 결측인 행은 버리고, 남은 결측은 0 으로 채운다.

    Returns:
        PBO · 조합별 로짓 · 평가한 조합 수 · IS 최적 전략의 OOS Sharpe 를 담은 `PBOResult`.

    Raises:
        ValueError: 전략(열)이 2개 미만이거나 관측이 `n_blocks * 2` 개 미만일 때.
    """
    m = trial_returns.dropna(how="all").fillna(0.0).to_numpy()
    t_obs, n_cfg = m.shape
    if n_cfg < 2 or t_obs < n_blocks * 2:
        raise ValueError(
            f"PBO 에는 전략 2개 이상, 관측치 {n_blocks * 2}개 이상이 필요합니다 "
            f"(현재 {n_cfg}개 전략 × {t_obs}개 관측)"
        )

    blocks = np.array_split(np.arange(t_obs), n_blocks)
    all_combos = list(combinations(range(n_blocks), n_blocks // 2))
    if len(all_combos) > max_splits:
        rng = np.random.default_rng(seed)
        idx = rng.choice(len(all_combos), size=max_splits, replace=False)
        all_combos = [all_combos[i] for i in idx]

    # 블록별 합·제곱합·개수를 한 번만 만들고, 조합마다 IS/OOS 를 더해서 Sharpe 를 낸다.
    # 전역 평균을 먼저 빼 두면 (분산은 불변) 제곱합 상쇄 오차가 작다. 수학은 원본의
    # mean / std(ddof=1) 과 같고, 차이는 부동소수 합산 순서뿐이다.
    centered = m - m.mean(axis=0, keepdims=True)
    gmean = m.mean(axis=0)
    b_sum = np.stack([centered[b].sum(axis=0) for b in blocks])  # (n_blocks, n_cfg)
    b_sq = np.stack([(centered[b] ** 2).sum(axis=0) for b in blocks])
    b_n = np.array([len(b) for b in blocks], dtype=float)
    sel = np.zeros((len(all_combos), n_blocks), dtype=float)
    for i, combo in enumerate(all_combos):
        sel[i, list(combo)] = 1.0

    def _sharpe(sel_mat: np.ndarray) -> np.ndarray:
        n = sel_mat @ b_n  # (n_combos,)
        s1 = sel_mat @ b_sum  # (n_combos, n_cfg)
        s2 = sel_mat @ b_sq
        mu_c = s1 / n[:, None]
        var = (s2 - n[:, None] * mu_c**2) / (n[:, None] - 1.0)
        sd = np.sqrt(np.maximum(var, 0.0))
        mu = mu_c + gmean[None, :]
        return np.asarray(np.divide(mu, sd, out=np.zeros_like(mu), where=sd > 0))

    is_sr = _sharpe(sel)
    oos_sr = _sharpe(1.0 - sel)
    best = np.argmax(is_sr, axis=1)
    rows = np.arange(len(all_combos))
    # OOS 상대순위 ω ∈ (0,1): 1 이면 OOS 에서도 1등
    omega = stats.rankdata(oos_sr, axis=1)[rows, best] / (n_cfg + 1.0)
    logits_arr = np.log(omega / (1.0 - omega))
    return PBOResult(
        pbo=float((logits_arr < 0).mean()),
        logits=logits_arr,
        n_splits=len(all_combos),
        oos_sharpe_of_is_best=oos_sr[rows, best],
    )
