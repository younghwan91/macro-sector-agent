"""`msa picks <theme>` 오케스트레이션 — 특성 → 하드 필터 → (3축·바벨은 관찰) → 파일.

## 선정 규칙 (2026-08-24 개정)

**하드 제외를 통과한 적격 종목 전부. 테마 내 동일가중. 그것이 전부다.**

동일가중은 "가중치를 정한 것" 이 아니라 **정하지 않은 것**이다 — 적격 종목 사이를 갈라 놓을
근거가 이 경로에서 확인되지 않았으므로(`docs/15` §4 — B0·B1·B2 중 아무도 B3 를 이기지 못했다)
가르지 않는다. 새 가중치를 만든 것이 아니다 (`CLAUDE.md` §1).

`rank_score`(`composite`) · `rank` · `group` · 3축 백분위(`s_pct`·`t_pct`·`m_pct`) ·
바벨 라벨(`barbell_obs`)은 **관찰 지표**로 계속 계산·수록되지만 **무엇을 사는지를 정하지
않는다.** 근거·경위는 `journal/2026-08-24-l4-selection-retired.md`, 판정은 `docs/backtest-l4.md`
와 `docs/15` §4.

산출물 `state/picks/<asof>/<theme>/`:

| 파일 | 내용 |
|---|---|
| `ranking.csv` | 적격 종목 **전부**(= 선정 결과). 열 순서는 판단 재료(`JUDGMENT_COLUMNS`) 먼저 |
| `excluded.csv` | 제외된 **모든** 종목과 사유 (폐지·재무 없음·하드 필터) |
| `report.txt` | 사람이 읽는 리포트 — 논지 머리 · **명단 표** · 제외 · 상세 블록 |
| `meta.json` | asof·스토어 최종일·유니버스 계수·없는 입력·선언 상수·테마 통계·**논지** |

제외는 **수와 사유**로 보고한다 (`CLAUDE.md` §2).

## 2026-08-24 — 이 산출물이 누구에게 무엇을 하는 물건인가

사용자가 못박았다: **"가장 중요한 건 섹터를 잘 골라주는 것"** — 테마 안에서 **최종 종목과 진입
시점은 사람이 차트를 보고 정한다.** 그래서 이 모듈이 하는 일은 *고르는 것*이 아니라 **볼 만한
명단을 판단 재료와 함께 내놓는 것**까지다. 그 방향은 `docs/15` 의 선정 규칙 폐기와 정합한다 —
어떤 선정 규칙도 "적격 전부 동일가중" 을 못 이겼으므로 시스템이 고르지 않는다.

그때 **"관찰 지표로 강등" 한 것들이 여기서 명단의 판단 재료로 되살아난다.** 강등은 "선정에 안
쓴다" 였지 "안 보여준다" 가 아니었다. 되살아난 것은 **표시**뿐이고 판정은 하나도 바뀌지 않았다:

- `JUDGMENT_COLUMNS` 가 `ranking.csv` 의 앞으로 오고 리포트 표의 열이 된다 —
  `from_52w_high`(손익비) · `mcap` · `adv20_usd` · `net_debt_ebitda`+`nd_basis` · `cash_runway_q` ·
  `rs_rating` · `stage2`/`above_50d`/`vcp_base` · `penalties`/`red_flags`. **새 열은 없다.**
- `vcp_base` 는 실릴 때마다 `VCP_DEFECT_NOTE` 가 붙는다 (폭락 오탐은 2026-08-25 에
  고쳤고, 최신성·dry-up 한계는 남아 있다).
- 논지(`thesis_head`)가 명단 머리에 붙는다 — 없으면 "논지 없음 — L3 미실행" 이라 적는다.
- **유동성·저가 감점은 꺼져 있고**(`axes.PENALTY_ENABLED`, 2026-08-24 사용자 지시) 그 사실이
  리포트·`meta.json` 에 매번 적힌다. `adv20_usd` 열은 그대로 실린다 — 감점만 껐다.
"""

from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from msa.config import paths
from msa.data.store import Store, StoreError
from msa.fmt import ratio
from msa.io import write_snapshot
from msa.l4 import axes
from msa.l4.barbell import DEFAULT_TOP, Barbell, classify
from msa.l4.features import (
    ENTRY_PRICE_FEATURE,
    INPUTS_UNUSED,
    LIQUIDITY_FEATURE,
    FeatureSet,
    build_features,
)
from msa.themes import load_themes, membership_from_store
from msa.thesis import NO_THESIS_NOTE, ThesisHead, thesis_head

log = logging.getLogger(__name__)


#: 선정 라벨 — `ranking.csv` 의 `group` 열이 적격 종목 **전원**에게 갖는 값 (2026-08-24).
#: 옛 값 `ANCHOR`/`TORQUE` 는 "바벨의 어느 통에 뽑혔나" 였고, 그 선정이 폐기됐으므로 이 열은
#: 이제 남은 유일한 편입 근거인 **"하드 제외를 통과했다"** 만 담는다. 값이 한 종류인 것이
#: 동일가중의 표현이다 — 행을 가르는 열이 없다. 열을 지우지 않는 이유는 하위 호환
#: (`pipeline.assemble._RANKING_REQUIRED` · `l5.inputs` 의 `role`)이고, 옛 스냅샷의
#: `ANCHOR`/`TORQUE` 도 계속 읽힌다 (`assemble.ROLE_BY_GROUP`).
SELECTION_GROUP = "ELIGIBLE"

#: `RANKING_EXPORT_COLUMNS` 는 2026-08-25 에 삭제했다. 2026-08-24 에 명단 규약이
#: "적격 전부 · 열은 하나도 버리지 않는다" 로 바뀌면서 고정 부분집합을 쓸 자리가 사라졌는데
#: 상수만 남아 있었다. 열 순서는 `order_ranking_columns()` + `JUDGMENT_COLUMNS` 가 정한다.


#: **명단의 1급 열** — 사람이 차트를 열기 전에 읽는 판단 재료다 (2026-08-24 사용자 지시:
#: "가장 중요한 건 섹터를 잘 골라주는 것 · 최종 종목과 진입 시점은 사람이 차트를 보고 정한다").
#: `ranking.csv` 에서 `group`·`barbell_obs`·`rank` 바로 뒤로 올라가고, 리포트 표의 열 순서이기도
#: 하다. **열을 새로 만들지 않았다** — 전부 이미 계산되던 값이고, 바뀐 것은 순서(=표시)뿐이다.
#: `from_52w_high` 는 `features.py` 머리말이 "아무 로직도 읽지 않는다" 고 적어 둔 관찰 열이었다.
#: 그 지위는 그대로다 — **어떤 판정도 이 열을 읽지 않는다.** 사람이 읽을 뿐이다.
#: `adv20_usd`·`price` 도 남는다: 감점은 꺼졌지만(`axes.PENALTY_ENABLED`) 정보는 뺀 것이 아니다.
JUDGMENT_COLUMNS: tuple[str, ...] = (
    "survival_unjudged",
    "name",
    "mcap",
    ENTRY_PRICE_FEATURE,
    LIQUIDITY_FEATURE,
    "net_debt_ebitda",
    "nd_basis",
    "cash_runway_q",
    "from_52w_high",
    "from_52w_low",
    "rs_rating",
    "stage2",
    "above_50d",
    "vcp_base",
    "penalties",
    "red_flags",
)

#: `vcp_base` 를 싣는 곳마다 붙는 결함 표시 (`docs/06` §4 · `features.vcp_base` docstring).
#: 표시 없이 실으면 사람을 오도한다 — 이 값은 **폭락 중에도 True 가 나온다.**
#: `nd_basis` → 표에 찍는 말. **적자와 결측은 다른 사실이다** — 결측은 벤더가 그 분기
#: `ebitda` 를 안 준 것이고, 그 종목이 흑자일 수도 있다 (2026-08-25 실측: GSL 직전 3분기
#: EBITDA 130~139M · TTM EBIT 420M 인데 최신 분기만 NULL 이라 "적자 대체" 로 찍혔다).
_ND_BASIS_TEXT: dict[str, str] = {
    "mcap_nonpos": "EBITDA≤0 → 시총 대체",
    "mcap_missing": "EBITDA 결측 → 시총 대체 (적자라는 뜻이 아니다)",
    "mcap": "시총 대체",  # 옛 산출물 호환
}

VCP_DEFECT_NOTE = (
    "VCP* — `vcp_base` 는 2026-08-25 에 폭락 오탐을 고쳤다(마지막 수축 저점을 잃으면 False). "
    "남은 한계 둘: 수축의 **최신성을 요구하지 않고**(베이스 뒤 오래 횡보해도 True), "
    "dry-up 이 임계 없는 순부등호다(1% 차이도 통과 · docs/06 §4·§8.2). "
    "참고로만 읽고, 고점 대비(52wH)를 함께 보라"
)


#: 편입 불가 테마의 명단 머리에 붙는 배너. 없으면 탈락 테마의 명단이 "선정 · ELIGIBLE ·
#: 동일가중" 이라는 말을 달고 확정 포트폴리오처럼 읽힌다 (2026-08-25 검토에서 지적).
def ineligible_banner(head: ThesisHead) -> list[str]:
    """`portfolio_eligible=False` 일 때 명단 위에 붙는 경고. 통과면 빈 목록.

    Args:
        head: 테마 논지 요약.

    Returns:
        리포트 줄 목록 (끝에 빈 줄 하나). 산출 주체 표기 없음 · 논지 없음 · 편입 불가
        판정의 세 경우에 문구가 다르다.
    """
    if head.eligible:
        return []
    if head.found and not head.trusted:
        return [
            "⚠ 이 테마의 논지는 **산출 주체 표기가 없다** — 확신도가 파이프라인의 산출이",
            "  아니라 손으로 적힌 값일 수 있다. 편입 판정으로 쓰지 마라.",
            "  다시 판별하라: `msa research <theme>`",
            "",
        ]
    if not head.found:
        return [
            "⚠ 이 테마는 **판별을 거치지 않았다** (논지 없음). 아래는 재무 하드 필터를",
            "  통과했다는 사실일 뿐 후보 명단이 아니다 — `msa research <theme>` 로",
            "  판정을 먼저 받아라.",
            "",
        ]
    conf = f"{head.cycle_confidence:g}" if head.cycle_confidence is not None else "?"
    return [
        f"⚠ 이 테마는 **편입 불가 판정**이다 (확신도 {conf} · 게이트 {head.gate or '?'}).",
        "  게이트 `passed` 는 '기각 조항에 안 걸렸다' 는 뜻이지 '살 수 있다' 가 아니다.",
        "  아래는 재무 하드 필터를 통과한 명단이지 **후보 명단이 아니다.**",
        "",
    ]


def order_ranking_columns(ranking: pd.DataFrame) -> pd.DataFrame:
    """명단 열 순서 — 선정 라벨 · 관찰 순위 · **판단 재료** · 나머지. 열은 하나도 버리지 않는다.

    Args:
        ranking: 명단 표.

    Returns:
        열 순서만 바꾼 표. 비어 있으면 그대로 돌려준다.
    """
    if ranking.empty:
        return ranking
    lead = [c for c in ("group", "barbell_obs", "rank") if c in ranking.columns]
    judge = [c for c in JUDGMENT_COLUMNS if c in ranking.columns]
    rest = [c for c in ranking.columns if c not in (*lead, *judge)]
    return ranking[[*lead, *judge, *rest]]


def read_ranking(path: Path | str) -> pd.DataFrame:
    """저장된 `ranking.csv` → index ticker 프레임 (`write_snapshot` 의 역). 필수 열이 빠지면 예외 —
    다른 스냅샷 형식을 조용히 읽지 않는다 (`CLAUDE.md` §2).

    Args:
        path: `ranking.csv` 경로.

    Returns:
        index 를 문자열 티커로 바꾼 프레임.

    Raises:
        FileNotFoundError: 파일이 없을 때.
        ValueError: `group`·`rank`·`composite` 열 중 하나라도 없을 때.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"ranking.csv 가 없다: {p}")
    df = pd.read_csv(p, index_col=0)
    df.index = df.index.astype(str)
    missing = [c for c in ("group", "rank", "composite") if c not in df.columns]
    if missing:
        raise ValueError(f"{p}: ranking.csv 에 열이 없다 {missing} — L4 산출물이 아니다")
    return df


@dataclass(frozen=True)
class PicksResult:
    """`run_picks` 의 산출 묶음 — 테마 하나의 L4 명단과 그 근거.

    Attributes:
        theme: 테마 id.
        asof: 데이터 기준일 (스토어 최종일로 잘린 값).
        ranking: 적격 종목 명단 (index ticker, `rank` 순). 전원이 선정이다.
        excluded: 제외 종목 (index ticker · `stage`·`reason`).
        barbell: 관찰용 바벨 라벨.
        features: 명단을 만든 특성 묶음.
        meta: `meta.json` 에 쓰는 사전.
        report: 사람용 리포트 텍스트.
        out_dir: 저장 디렉터리. 저장하지 않았으면 `None`.
    """

    theme: str
    asof: pd.Timestamp
    ranking: pd.DataFrame  # index ticker — 적격 종목, rank 순
    excluded: pd.DataFrame  # index ticker — reason, stage
    barbell: Barbell
    features: FeatureSet
    meta: dict[str, Any]
    report: str
    out_dir: Path | None


def rank_theme(
    fs: FeatureSet, *, top: int = DEFAULT_TOP
) -> tuple[pd.DataFrame, pd.DataFrame, Barbell]:
    """특성 표 → (ranking, excluded, barbell). 순수 함수 — 합성 FeatureSet 으로 테스트된다.

    **선정은 하드 제외를 통과한 적격 종목 전부다** (2026-08-24 · 모듈 docstring). `ranking` 의
    모든 행이 선정이고 서로 동일가중이며, `group` 은 전원 `SELECTION_GROUP` 이다.

    `top` 은 **관찰용 바벨 라벨(`barbell_obs`)의 개수**일 뿐 선정 개수가 아니다. 반환되는
    `ranking` 의 행 수는 `top` 과 무관하다.

    Args:
        fs: 테마 특성 묶음.
        top: 관찰용 바벨 라벨 개수.

    Returns:
        `(ranking, excluded, barbell)`. `excluded` 는 비상장(`listing`)과 하드 필터
        (`hard_filter`) 제외를 사유와 함께 담는다. 적격 종목이 없으면 `ranking` 은 빈 표이고
        바벨도 비어 있다.
    """
    uni = fs.universe
    ex_rows: list[dict[str, Any]] = []
    for tk in uni.index[~uni["listed"]]:
        why = (
            "폐지" if str(uni.loc[tk, "is_delisted"]) == "Y" else "asof 이전 10거래일 내 가격 없음"
        )
        ex_rows.append({"ticker": str(tk), "stage": "listing", "reason": why})
    hf = (
        axes.hard_filters(fs.frame)
        if len(fs.frame)
        else pd.DataFrame(columns=["reason", "excluded"])
    )
    for tk in hf.index[hf["excluded"].astype(bool)]:
        ex_rows.append(
            {"ticker": str(tk), "stage": "hard_filter", "reason": str(hf.loc[tk, "reason"])}
        )
    excluded = pd.DataFrame(ex_rows, columns=["ticker", "stage", "reason"]).set_index("ticker")
    eligible = fs.frame.loc[~fs.frame.index.isin(excluded.index)] if len(fs.frame) else fs.frame
    if eligible.empty:
        ranking = pd.DataFrame()
        return ranking, excluded, Barbell([], [])
    sc = axes.score(eligible)
    # 바벨은 관찰 — 이 라벨은 ranking 의 행을 하나도 걸러 내지 않는다 (2026-08-24)
    bb = classify(sc.join(eligible[["marginal_producer"]]), top=top)
    ranking = sc.join(eligible, how="left")
    ranking.insert(0, "group", SELECTION_GROUP)
    ranking.insert(1, "barbell_obs", [bb.label(str(t)) for t in ranking.index])
    # **생존을 판정하지 못한 종목을 명단에 표시한다** (2026-08-26 · `docs/20` §4.2-B).
    # 예전에는 이 종목들을 하드 제외했는데, 실측에서 그것이 재무 위험이 아니라 데이터
    # 커버리지를 자르고 있었다(유니레버·BAT·미즈호). 제외를 멈춘 대신 **평가하지 못했다는
    # 사실이 사라지지 않게** 열로 싣는다 (`CLAUDE.md` §2).
    ranking.insert(2, "survival_unjudged", axes.survival_unjudged_reason(eligible))
    return order_ranking_columns(ranking), excluded, bb


def run_picks(
    theme_id: str,
    *,
    asof: str | None = None,
    top: int = DEFAULT_TOP,
    write: bool = True,
    themes_path: Path | None = None,
    out_root: Path | None = None,
    allow_fetch: bool = True,
    with_physical: bool = True,
) -> PicksResult:
    """테마 하나의 L4 산출물. **선정 = 적격 종목 전부 · 동일가중** (`rank_theme`).

    `top` 은 관찰용 바벨 라벨의 개수일 뿐 선정 개수가 아니다 — 무엇이 산출물에 남는지를 바꾸지
    않는다.

    Args:
        theme_id: 테마 id.
        asof: 기준일 `YYYY-MM-DD`. `None` 이면 스토어 최종일. 논지 조회는 이 요청 기준일로 한다.
        top: 관찰용 바벨 라벨 개수.
        write: True 면 `<root>/<asof>/<theme_id>/` 에 ranking·excluded·report·meta 를 쓴다.
        themes_path: 테마 YAML 경로. `None` 이면 기본 경로.
        out_root: 저장 루트. `None` 이면 `paths().picks`.
        allow_fetch: 참조 상품가를 원천에서 내려받아도 되는가.
        with_physical: 상품가 탄력성을 계산할지.

    Returns:
        명단·제외·바벨·특성·meta·리포트를 담은 `PicksResult`.

    Raises:
        KeyError: 모르는 테마 id 일 때.
        StoreError: 배정된 구성원이 0개이거나 특성 표를 만들 스토어 데이터가 부족할 때.
    """
    p = paths()
    themes = load_themes(themes_path)
    theme = themes.get(theme_id)
    with Store(p.duckdb) as store:
        membership = membership_from_store(store, themes)
        if not membership.members(theme_id):
            raise StoreError(f"{theme_id}: 배정된 구성원이 0개다")
        fs = build_features(
            store, theme, membership, asof, allow_fetch=allow_fetch, with_physical=with_physical
        )
    ranking, excluded, bb = rank_theme(fs, top=top)

    n_hard = int((excluded["stage"] == "hard_filter").sum()) if len(excluded) else 0
    n_listing = int((excluded["stage"] == "listing").sum()) if len(excluded) else 0
    unapplied = _unapplied_filters(fs, ranking)
    picks_meta: dict[str, Any] = {
        "theme": theme_id,
        "name_ko": theme.name_ko,
        "asof": str(fs.asof.date()),
        "store_end": str(fs.store_end.date()),
        "top": top,
        "universe": {
            "members": fs.n_members,
            "listed": fs.n_listed,
            "excluded_listing": n_listing,
            "excluded_hard_filter": n_hard,
            "eligible": len(ranking),
            "min_constituents": theme.min_constituents,
            "below_min_constituents": bool(len(ranking) < theme.min_constituents),
            # `docs/06` §5 는 min_constituents 미달 시 ETF 대체를 규정하지만 **L4·L5 경로에
            # 구현이 없다** (`etf_proxy` 는 L1 검증용). 2026-08-24 까지 리포트가 대체를 한 것처럼
            # 적고 있었다 — 문구를 고치고 `docs/06` §8.4 에 미구현으로 올렸다.
            "etf_fallback_declared": theme.etf_proxy,
            "etf_fallback_implemented": False,
            "etf_fallback_note": (
                "docs/06 §5 가 규정하나 미구현 (docs/06 §8.4). etf_proxy 는 L1 검증용이고 "
                "L4/L5 경로에서 읽히지 않는다 — 미달이어도 대체하지 않는다"
            ),
        },
        "selection": {
            "rule": "하드 제외 통과 종목 전부 · 테마 내 동일가중 (docs/06 §5.1·§6.1 · docs/15 §5)",
            "n_selected": len(ranking),
            "group_label": SELECTION_GROUP,
            "retired": (
                "바벨 선정(앵커/토크 2~4 종목)과 종합 점수 랭킹은 2026-08-24 에 선정 경로에서 "
                "빠졌다 — journal/2026-08-24-l4-selection-retired.md"
            ),
            "observation_only": [
                "rank",
                "composite",
                "s_pct",
                "t_pct",
                "m_pct",
                "barbell_obs",
            ],
            "open_question": (
                "운용 가능한 K(테마당 몇 종목까지 실제로 들 것인가)는 정하지 않았다 — "
                "새 사전 등록이 필요하다 (docs/06 §6.2)"
            ),
        },
        "barbell_observation": {
            "anchors": bb.anchors,
            "torques": bb.torques,
            "anchor_count_share": bb.anchor_share,
            "top": top,
            "note": "관찰용 — 선정에 쓰이지 않는다. 비중 밴드도 마찬가지",
            "weight_band_doc": "앵커 55~70% / 토크 30~45% (docs/06 §5, 2026-08-24 이전 판)",
        },
        # 입력이 없어 **걸지 못한** 하드 필터의 종목 수 — 제외가 아니다 (2026-08-24 재개정).
        # 이 수가 보이지 않으면 리포트가 "만기벽 필터가 있다" 고 말하면서 실제로는 그 필터가
        # 걸리지 않은 종목을 적격으로 내놓는다 (`CLAUDE.md` §2 · `docs/06` §2.1).
        "filters_unapplied": unapplied,
        "inputs_unavailable": fs.inputs_unavailable,
        "inputs_unused": INPUTS_UNUSED,
        "inputs_missing_per_stock": _inputs_missing(ranking),
        # `net_debt_ebitda` 는 EBITDA>0 이면 순부채/EBITDA, EBITDA≤0 이면 순부채/시총이다
        # (`docs/06` §2 가 선언한 대체). **하드 제외 임계 6× 는 basis 와 무관하게 같은 값**이라
        # 시총 공간에서는 사실상 발동하지 않는다 — 어느 종목이 어느 공간에서 평가됐는지를
        # 산출물에 남긴다 (`docs/06` §8.2 · `docs/backtest-l4.md` §10 #12).
        "nd_basis_counts": _nd_basis_counts(ranking),
        "theme_stats": fs.theme_stats,
        "declared": axes.declared_constants(),
        "pit": "datekey ≤ asof, first-reported per calendardate (features.py)",
    }
    # 논지 — 명단 위에 붙는 한 줄 + 무효화 조건. 없으면 없다고 적는다.
    # 기준일은 **요청한 asof**(사람이 결정하는 날)이지 `fs.asof`(스토어 최종일로 잘린 데이터
    # 기준일)가 아니다. 둘이 갈리는 것은 스토어가 뒤처졌을 때이고, 그때 이미 존재하는 논지를
    # 숨기면 명단이 근거 없이 나온다. asof 이후의 논지는 여전히 찾지 않는다 (PIT 규약).
    head = thesis_head(theme_id, asof or str(fs.asof.date()))
    picks_meta["thesis"] = {
        "found": head.found,
        "source": head.source or None,
        "claim": head.claim or None,
        "invalidations": list(head.invalidations),
        "cycle_confidence": head.cycle_confidence,
        "gate": head.gate,
        "note": None if head.found else NO_THESIS_NOTE,
    }
    report = render_report(
        fs, ranking, excluded, bb, picks_meta, theme_name=theme.name_ko, thesis=head
    )

    out_dir: Path | None = None
    if write:
        root = out_root if out_root is not None else p.picks
        out_dir = write_snapshot(
            root / str(fs.asof.date()) / theme_id,
            frames={"ranking.csv": ranking, "excluded.csv": excluded},
            texts={"report.txt": report},
            jsons={"meta.json": picks_meta},
        )
        log.info("picks: 저장 %s", out_dir)
    return PicksResult(theme_id, fs.asof, ranking, excluded, bb, fs, picks_meta, report, out_dir)


def _txt(r: pd.Series, key: str) -> str:
    """행의 문자열 셀 — 없음·None·NaN·빈 문자열은 전부 `""`.

    Args:
        r: 명단의 한 행.
        key: 열 이름.

    Returns:
        셀 값의 문자열.
    """
    return str(r.get(key, "") or "")


def _unapplied_filters(fs: FeatureSet, ranking: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """하드 필터별 **미적용** 계수 (`axes.FILTER_UNAPPLIED_CODES`).

    `n_evaluated` 는 재무가 있어 하드 필터를 실제로 돌린 종목 수, `n_unapplied` 는 그중 입력이
    없어 그 필터를 걸지 못한 수, `n_unapplied_eligible` 는 그러고도 적격으로 남은 수다.
    셋째가 이 저장소가 실제로 신경 쓰는 수다 — 리포트에 나오는 종목 중 그 필터를 통과한 것이
    아니라 **평가받지 않은** 것이 몇인가.

    Args:
        fs: 테마 특성 묶음.
        ranking: 적격 종목 명단.

    Returns:
        코드 → `filter`·`column`·`n_evaluated`·`n_unapplied`·`n_unapplied_eligible`·`note`.
        특성 표가 비면 빈 사전.
    """
    out: dict[str, dict[str, Any]] = {}
    if not len(fs.frame):
        return out
    flags = axes.unapplied_filter_flags(fs.frame)
    evaluated = fs.frame["fund_calendardate"].notna()
    for code in axes.FILTER_UNAPPLIED_CODES:
        f = flags[code]
        elig = f.loc[f.index.isin(ranking.index)] if len(ranking) else f.iloc[:0]
        out[code] = {
            "filter": axes.HARD_REASON_LABELS[code],
            "column": axes.FILTER_UNAPPLIED_COLUMN[code],
            "n_evaluated": int(evaluated.sum()),
            "n_unapplied": int(f.sum()),
            "n_unapplied_eligible": int(elig.sum()),
            "note": axes.FILTER_UNAPPLIED_LABELS[code],
        }
    return out


def _nd_basis_counts(ranking: pd.DataFrame) -> dict[str, int]:
    """`nd_basis` 분포 — `ebitda` · `mcap_nonpos`(EBITDA≤0) · `mcap_missing`(EBITDA 결측) · `n/a`.

    적자와 결측을 나눠 센다: 결측은 **흑자일 수도 있다** (2026-08-25 실측: GSL·CMRE).

    Args:
        ranking: 적격 종목 명단.

    Returns:
        `nd_basis` 값 → 종목 수. 명단이 비거나 열이 없으면 빈 사전.
    """
    if ranking.empty or "nd_basis" not in ranking.columns:
        return {}
    return {str(k): int(v) for k, v in ranking["nd_basis"].astype(str).value_counts().items()}


def _inputs_missing(ranking: pd.DataFrame) -> dict[str, dict[str, str]]:
    """종목별로 S·T·M 축의 결측 구성 요소를 모은다.

    Args:
        ranking: 적격 종목 명단 (`s_/t_/m_inputs_missing` 열).

    Returns:
        티커 → 축 → 결측 구성 요소 문자열. 결측이 없는 종목·축은 빠진다.
    """
    out: dict[str, dict[str, str]] = {}
    if ranking.empty:
        return out
    for tk, r in ranking.iterrows():
        d = {
            axis: _txt(r, key)
            for axis, key in (
                ("S", "s_inputs_missing"),
                ("T", "t_inputs_missing"),
                ("M", "m_inputs_missing"),
            )
            if _txt(r, key)
        }
        if d:
            out[str(tk)] = d
    return out


# ---------------------------------------------------------------- 리포트


def _yn(v: Any) -> str:
    """불리언 셀 → 리포트 문구.

    Args:
        v: 불리언 또는 결측(`None`·NaN·`pd.NA`).

    Returns:
        `"예"`·`"아니오"`, 결측이면 `"n/a"`.
    """
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA:
        return "n/a"
    return "예" if bool(v) else "아니오"


def _signed_pct(x: Any, unit: str = "%") -> str:
    """비율 → 부호 있는 정수 백분율 (`+12%`·`-3pp`·`+20%/y`). 결측은 `n/a`.

    Args:
        x: 소수 비율 (0.12 = 12%).
        unit: 숫자 뒤에 붙일 단위 문자열.

    Returns:
        표시 문자열.
    """
    return "n/a" if x is None or pd.isna(x) else f"{float(x) * 100:+.0f}{unit}"


def _dw(s: str) -> int:
    """터미널 표시 폭 — 한글·전각 기호는 2칸이다. `len` 으로 맞추면 표가 어긋나고, 어긋난 표는
    숫자를 잘못 읽게 한다 (열이 밀리면 시총 칸의 값을 런웨이로 읽는다).

    Args:
        s: 문자열.

    Returns:
        East Asian Width 가 W·F 인 문자를 2칸, 나머지를 1칸으로 센 폭.
    """
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def _pad(s: str, width: int) -> str:
    """표시 폭 기준으로 오른쪽에 공백을 채운다.

    Args:
        s: 문자열.
        width: 목표 표시 폭. `s` 가 이미 더 넓으면 자르지 않는다.

    Returns:
        공백을 덧붙인 문자열.
    """
    return s + " " * max(0, width - _dw(s))


def _is_true(v: Any) -> bool:
    """엄격한 참 — `None`·`pd.NA`·NaN 은 전부 거짓. 결측을 "아니오" 가 아니라 **표시 안 함**으로
    두기 위한 것이다 (표에 `Stage2` 가 없으면 아니거나 모르거나 둘 중 하나이고, 어느 쪽인지는
    아래 상세 블록의 `n/a` 가 답한다).

    Args:
        v: 판정할 값.

    Returns:
        결측이 아니고 참으로 평가되면 True.
    """
    if v is None or v is pd.NA:
        return False
    if isinstance(v, float) and pd.isna(v):
        return False
    return bool(v)


def _usd_compact(x: Any) -> str:
    """$1.2B · $340M · $0.9M. 결측은 `n/a` — 시총·거래대금이 같은 꼴로 보인다.

    Args:
        x: 달러 금액 (숫자로 못 바꾸면 결측).

    Returns:
        B·M·K 접미사를 붙인 소수 한 자리 금액. 1,000 미만이면 정수 달러.
    """
    v = _numv(x)
    if pd.isna(v):
        return "n/a"
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= div:
            return f"${v / div:,.1f}{suf}"
    return f"${v:,.0f}"


def _numv(x: Any) -> float:
    """단일 값 → float (NaN 은 NaN). `pd.to_numeric` 은 스칼라 오버로드가 좁아 Series 로 감싼다.

    Args:
        x: 임의의 스칼라.

    Returns:
        float. 숫자로 못 바꾸면 NaN.
    """
    return float(pd.to_numeric(pd.Series([x]), errors="coerce").iloc[0])


def _price(x: Any) -> str:
    """기준가 — 센트까지 (`$15.05`). 시총과 달리 반올림하지 않는다: 저가주에서 1센트가 자릿수다.

    Args:
        x: 가격 (달러).

    Returns:
        `$` 와 소수 둘째 자리까지의 문자열. 결측이면 `n/a`.
    """
    v = _numv(x)
    return "n/a" if pd.isna(v) else f"${v:,.2f}"


def _q(x: Any) -> str:
    """런웨이 분기 — `8.0Q` · FCF ≥ 0 이면 `∞`.

    Args:
        x: 런웨이 (분기 수, 무한대 가능).

    Returns:
        표시 문자열. 결측이면 `n/a`.
    """
    v = _numv(x)
    if pd.isna(v):
        return "n/a"
    return "∞" if v == float("inf") else f"{v:.1f}Q"


def _nd_cell(r: pd.Series) -> str:
    """ND 배수 — **basis 를 셀 안에 적는다.** EBITDA≤0 이면 시총 공간이고 6× 임계가 사실상
    발동하지 않는다 (`docs/06` §8.2). basis 없이 숫자만 보이면 다른 종목과 같은 축으로 읽힌다.

    Args:
        r: 명단의 한 행 (`net_debt_ebitda`·`nd_basis`).

    Returns:
        basis 가 `ebitda` 면 `<값>x`, `mcap_nonpos`·`mcap_missing`(옛 산출물은 `mcap`)이면
        `<값>x(시총)`, 그 밖이면 `<값>x(?)`.
        값이 없으면 `n/a`.
    """
    v = ratio(_numv(r.get("net_debt_ebitda")))
    basis = str(r.get("nd_basis", "") or "")
    if v == "n/a":
        return "n/a"
    return (
        f"{v}x"
        if basis == "ebitda"
        else (f"{v}x(시총)" if basis.startswith("mcap") else f"{v}x(?)")
    )


def _table_flags(r: pd.Series) -> str:
    """비고 칸 — 감점·레드플래그·부분 축·모멘텀 불리언. 사실만 잇는다.

    Args:
        r: 명단의 한 행.

    Returns:
        공백으로 이은 비고 문자열. 해당 사항이 없으면 빈 문자열.
    """
    bits: list[str] = []
    if _txt(r, "penalties"):
        bits.append(f"감점[{_txt(r, 'penalties')}]")
    if _txt(r, "red_flags"):
        bits.append(f"레드플래그[{_txt(r, 'red_flags')}]")
    mom = [
        n
        for n, k in (("Stage2", "stage2"), ("50d↑", "above_50d"), ("VCP*", "vcp_base"))
        if _is_true(r.get(k))
    ]
    if mom:
        bits.append("/".join(mom))
    if bool(r.get("s_partial", False)):
        bits.append("S부분")
    if bool(r.get("composite_partial", False)):
        bits.append("종합부분")
    return " ".join(bits)


#: 명단 표의 열 — (머리, 폭, 값 함수). `docs/06` 이 준 지표만 쓴다 (새 계산 없음).
_TABLE_COLS: tuple[tuple[str, int, Any], ...] = (
    ("종목", 7, lambda tk, r: tk),
    ("시총", 8, lambda tk, r: _usd_compact(r.get("mcap"))),
    ("가격", 8, lambda tk, r: _price(r.get("price"))),
    ("ADV20", 8, lambda tk, r: _usd_compact(r.get("adv20_usd"))),
    ("ND/EBITDA", 13, lambda tk, r: _nd_cell(r)),
    ("런웨이", 7, lambda tk, r: _q(r.get("cash_runway_q"))),
    ("52wH", 7, lambda tk, r: _signed_pct(r.get("from_52w_high"))),
    ("52wL", 7, lambda tk, r: _signed_pct(r.get("from_52w_low"))),
    ("RS", 4, lambda tk, r: ratio(r.get("rs_rating"), digits=0)),
    ("비고", 0, lambda tk, r: _table_flags(r)),
)


#: 명단 표의 머리 (`msa picks` 리포트와 `msa run daily` 다이제스트가 **같은 열**을 쓴다).
TABLE_HEADERS: tuple[str, ...] = tuple(h for h, _w, _f in _TABLE_COLS)


def judgment_cells(ticker: str, row: Any) -> list[str]:
    """한 종목의 표 칸 — `TABLE_HEADERS` 순서. `row` 는 `.get` 이 되는 것이면 된다
    (`pd.Series` · `dict`). 다이제스트가 `digest.json` 의 dict 로 같은 칸을 그린다 —
    포맷이 두 벌이면 같은 종목이 리포트와 다이제스트에서 다른 숫자로 보인다.

    Args:
        ticker: 티커 (첫 칸).
        row: 그 종목의 값 (`.get` 을 지원하는 매핑).

    Returns:
        `TABLE_HEADERS` 순서의 셀 문자열 목록.
    """
    return [f(ticker, row) for _h, _w, f in _TABLE_COLS]


def judgment_table(ranking: pd.DataFrame) -> list[str]:
    """명단 표 — 사람이 차트를 열기 전에 읽는 판단 재료 (`JUDGMENT_COLUMNS`).

    **선정은 이 표의 모든 행이다** (동일가중). 열의 어느 것도 순서를 정하지 않는다 — 정렬은
    관찰 순위(`rank`)이고, 그 순위는 선정에 쓰이지 않는다 (`axes.score` docstring).

    Args:
        ranking: 적격 종목 명단 (행 순서 그대로 그린다).

    Returns:
        머리줄 · 구분선 · 종목별 줄의 목록 (각 줄은 두 칸 들여쓰기). 명단이 비면 안내 한 줄.
    """
    if ranking.empty:
        return ["  적격 종목 없음"]
    heads = list(TABLE_HEADERS)
    rows = [judgment_cells(str(tk), r) for tk, r in ranking.iterrows()]
    # 폭은 선언값과 실제 내용 중 큰 쪽 — 표가 깨지면 숫자를 잘못 읽는다 (열이 밀린다)
    widths = [
        max(w, _dw(h), *(_dw(x[i]) for x in rows))
        for i, (h, w) in enumerate((h, w) for h, w, _f in _TABLE_COLS)
    ]
    out = ["  " + "  ".join(_pad(h, w) for h, w in zip(heads, widths, strict=True)).rstrip()]
    out.append("  " + "-" * _dw(out[0]))  # 머리줄 길이 — 마지막 열(비고)은 가변이라 세지 않는다
    for row in rows:
        out.append("  " + "  ".join(_pad(c, w) for c, w in zip(row, widths, strict=True)).rstrip())
    return out


def excluded_lines(excluded: pd.DataFrame) -> list[str]:
    """제외 종목과 사유 — 명단 **아래**에 붙는다. "왜 이 종목이 없나" 를 사람이 확인할 수 있어야
    한다 (`CLAUDE.md` §2 — 수와 사유). 한 행도 접지 않는다.

    Args:
        excluded: 제외 표 (index ticker · `stage`·`reason`).

    Returns:
        단계별 수를 담은 머리줄과 종목별 사유 줄. 제외가 없으면 `제외 0` 한 줄.
    """
    if not len(excluded):
        return ["  제외 0"]
    by_stage = excluded["stage"].astype(str).value_counts().to_dict() if "stage" in excluded else {}
    out = [
        "  제외 "
        + str(len(excluded))
        + (
            "  (" + " · ".join(f"{k} {v}" for k, v in sorted(by_stage.items())) + ")"
            if by_stage
            else ""
        )
    ]
    for tk, r in excluded.iterrows():
        out.append(f"  {tk!s:<8} [{r['stage']}] {r['reason']}")
    return out


def _stock_block(tk: str, r: pd.Series, theme: str, group: str) -> list[str]:
    """종목 한 블록. `group` 은 선정 라벨(전원 동일), 머리의 등수·종합·바벨은 관찰 지표다.

    Args:
        tk: 티커.
        r: 명단의 한 행 (`axes.score` 열과 특성 열).
        theme: 테마 id.
        group: 선정 라벨.

    Returns:
        머리 · S 줄 · 감점 줄 · T 줄 · M 줄 · 하드필터 줄, 결측 입력이 있으면 주의 줄.
    """
    f = ratio
    bb_obs = _txt(r, "barbell_obs")
    head = (
        f"{tk} · {theme} · {group or '—'}   [관찰 #{int(r['rank'])} · "
        f"종합 {f(r['composite'], digits=2)}" + (f" · 바벨 {bb_obs}" if bb_obs else "") + "]"
    )
    if r.get("name") is not None and str(r.get("name")) != "nan":
        head += f"   ({r['name']})"
    nd_basis = str(r.get("nd_basis", "n/a"))
    if nd_basis == "ebitda":
        nd_txt = f"ND/EBITDA {f(r['net_debt_ebitda'])}×"
    elif nd_basis in _ND_BASIS_TEXT:
        nd_txt = f"ND/시총 {f(r['net_debt_ebitda'])}×({_ND_BASIS_TEXT[nd_basis]})"
    else:
        nd_txt = "ND/EBITDA n/a"
    dil_txt = _signed_pct(r.get("dilution_3y"), "%/y")
    rb = r.get("runway_basis_q")
    rb_txt = "" if rb is None or pd.isna(rb) or float(rb) == 4 else f"({int(rb)}Q 기준)"
    adv_m = f(pd.to_numeric(r["adv20_usd"], errors="coerce") / 1e6)
    lines = [
        head,
        f"  S {f(r['s_pct'], digits=2)}  runway {f(r['cash_runway_q'])}q{rb_txt} · {nd_txt} · "
        f"만기벽(12m) {f(r['maturity_wall_12m'], digits=2)} · 희석 3y {dil_txt} · "
        f"이자보상 {f(r['interest_coverage'])} · 시총 {_usd_compact(r.get('mcap'))} · "
        f"ADV ${adv_m}M · 가격 ${f(r['price'], digits=2)}",
    ]
    pen = _txt(r, "penalties")
    rf = _txt(r, "red_flags")
    lines.append(
        f"      감점 {int(r.get('n_penalties', 0))}/{int(r.get('n_penalty_evaluable', 0))}"
        + (f" [{pen}]" if pen else "")
        + (f" · 레드플래그 [{rf}]" if rf else "")
        # S 하위 항목이 빠지면 `s_raw` 는 남은 항목만으로 재정규화된다 — 모름이 최상으로
        # 보일 수 있어 그 사실을 여기 적는다 (2026-08-24 · `axes.survival` docstring)
        + (" · S 부분(하위 항목 결측 — 재정규화)" if bool(r.get("s_partial", False)) else "")
    )
    mh_txt = _signed_pct(r.get("margin_headroom"), "pp")
    lines.append(
        f"  T {f(r['t_pct'], digits=2)}  마진여지 P75까지 {mh_txt} · "
        f"opleverage {f(r['opleverage'])}× (증분마진 {f(r['incremental_margin'], digits=2)}) · "
        f"고정비율 {f(r['fixed_cost_ratio'], digits=2)} · "
        f"가격탄력 {f(r['price_beta_hist'], digits=2)} · "
        f"EV/시총 {f(r['equity_leverage'], digits=2)} · "
        f"한계생산자 {_yn(r.get('marginal_producer'))}  [입력 {int(r.get('t_n_inputs', 0))}/6]"
    )
    lines.append(
        # `from_52w_high` 를 M 줄의 맨 앞으로 — 손익비를 사람이 가장 먼저 보는 값이다
        # (2026-08-24). M 축은 이 열을 읽지 않는다: 지위는 관찰 그대로다.
        f"  M {f(r['m_pct'], digits=2)}  52wH {_signed_pct(r.get('from_52w_high'))} · "
        f"52wL {_signed_pct(r.get('from_52w_low'))} · Stage2 {_yn(r.get('stage2'))} · "
        f"RS {f(r['rs_rating'], digits=0)} · VCP* 베이스 {_yn(r.get('vcp_base'))} · "
        f"50일선 위 {_yn(r.get('above_50d'))} · RVOL {f(r['rvol_expansion'], digits=2)}"
    )
    lines.append(
        "  하드필터: 통과"
        + ("  (종합 부분 — 축 결측)" if bool(r.get("composite_partial", False)) else "")
    )
    notes = [
        f"{axis} 입력 없음: {_txt(r, key)}"
        for axis, key in (
            ("S", "s_inputs_missing"),
            ("T", "t_inputs_missing"),
            ("M", "m_inputs_missing"),
        )
        if _txt(r, key)
    ]
    if notes:
        lines.append("  주의: " + " · ".join(notes))
    return lines


def render_report(
    fs: FeatureSet,
    ranking: pd.DataFrame,
    excluded: pd.DataFrame,
    bb: Barbell,
    meta: dict[str, Any],
    *,
    theme_name: str = "",
    thesis: ThesisHead | None = None,
) -> str:
    """테마 하나의 사람용 L4 리포트를 만든다.

    Args:
        fs: 테마 특성 묶음 (없는 입력 · 테마 통계).
        ranking: 적격 종목 명단.
        excluded: 제외 표.
        bb: 관찰용 바벨 라벨.
        meta: `run_picks` 가 만든 meta (`universe`·`asof`·`store_end`·`filters_unapplied` 등).
        theme_name: 머리에 쓸 테마 한글 이름.
        thesis: 논지 요약. `None` 이면 논지 없음으로 본다.

    Returns:
        줄바꿈으로 이은 리포트 텍스트. 편입 불가 테마면 명단 위에 경고 배너가 붙는다.
    """
    u = meta["universe"]
    anchor_share_txt = ratio(bb.anchor_share * 100 if bb.n else float("nan"), "%", 0)
    obs = meta.get("barbell_observation", {})
    head = thesis if thesis is not None else ThesisHead(fs.theme)
    L: list[str] = [
        f"■ {fs.theme} ({theme_name})  asof {meta['asof']} (스토어 {meta['store_end']})",
        "=" * 78,
        *(f"  {x}" for x in head.lines()),
        "",
        *ineligible_banner(head),
        f"구성원 {u['members']} → 상장 {u['listed']} (폐지/가격없음 {u['excluded_listing']}) → "
        f"하드 제외 {u['excluded_hard_filter']} → 적격 {u['eligible']}"
        + (
            f"   ※ min_constituents {u['min_constituents']} 미달 — "
            f"docs/06 §5 는 ETF 대체({u['etf_fallback_declared'] or 'ETF 미선언'})를 규정하나 "
            "**미구현**이다 (docs/06 §8.4). 이 실행은 대체하지 않았다"
            if u["below_min_constituents"]
            else ""
        ),
        "",
        (
            f"선정: 하드필터 통과 {u['eligible']} 종목 **전부** · 테마 내 동일가중 "
            f"(라벨 {SELECTION_GROUP})"
            if head.eligible
            else f"하드필터 통과: {u['eligible']} 종목 — **선정이 아니다** (테마가 편입 불가)"
        ),
        "  동일가중은 가중치를 정한 것이 아니라 정하지 않은 것이다 — 적격 종목 사이를 가를 근거가",
        "  이 경로에서 확인되지 않았다 (docs/15 §4·§5 · docs/06 §5.1·§6.1). 비중은 L5 가 정한다.",
        "  운용 가능한 K 는 정해져 있지 않다 — 새 사전 등록이 필요하다 (docs/06 §6.2).",
        "",
        f"바벨 (관찰용 · 선정에 쓰이지 않는다): 앵커 {len(bb.anchors)} "
        f"[{', '.join(bb.anchors) or '—'}] · 토크 {len(bb.torques)} "
        f"[{', '.join(bb.torques) or '—'}] · 앵커 수 비중 {anchor_share_txt}",
        f"  옛 규칙이라면 무엇을 골랐을까 — {obs.get('weight_band_doc', '')}",
        "",
    ]
    note = axes.disabled_penalty_note()
    L.append("없는 입력 (계산하지 않았다 — 빈 값이 아니라 '없다')")
    for k, v in fs.inputs_unavailable.items():
        L.append(f"  {k}: {v}")
    # 걸지 못한 하드 필터 — 제외가 아니라 **미적용**이다 (2026-08-24 재개정 · docs/06 §2.1).
    # 이 줄이 없으면 리포트가 만기벽 필터를 걸었다고 읽힌다 (CLAUDE.md §2).
    ua = meta.get("filters_unapplied", {})
    if ua:
        L.append("걸지 못한 하드 필터 (제외가 아니다 — 그 종목엔 이 필터가 적용되지 않았다)")
        for code, d in ua.items():
            L.append(
                f"  {code} {d['filter']}: 평가 대상 {d['n_evaluated']} 중 "
                f"미적용 {d['n_unapplied']} (그중 적격으로 남은 것 "
                f"{d['n_unapplied_eligible']}) — {d['column']} 결측 또는 미적용 업종"
            )
        L.append(
            "  선언된 필터는 maturity_wall_24m 이고 SF1 에 만기 스케줄이 없어 **누구에게도** "
            "계산되지 않는다."
        )
        L.append(
            "  E3 는 2026-08-26 부터 아무도 자르지 않는다 — 대용치 maturity_wall_12m(debtc/시총) "
            "은 값만 싣는다 (docs/06 §2.1.3)."
        )
    ts = fs.theme_stats
    L.append(
        f"테마 통계: 마진 자기이력 {ts.get('margin_hist_quarters', 0)}분기 · P75 마진 "
        f"{ratio(ts.get('theme_margin_p75', float('nan')), digits=3)} · 횡단면 P25 마진 "
        f"{ratio(ts.get('theme_margin_p25_xs', float('nan')), digits=3)} "
        f"(n={ts.get('theme_margin_n_xs', 0)}) · "
        f"RS 유니버스 {ts.get('rs_universe_n', 0)} · 가격탄력 {ts.get('price_beta_hist', {})}"
    )
    L += [
        "",
        f"명단 — 적격 {u['eligible']} 종목 **전부**. 아래 표가 판단 재료이고, 최종 종목과 진입",
        "시점은 사람이 차트를 보고 정한다. 표의 어느 열도 선정에 쓰이지 않는다.",
        *([note] if note else []),
        "-" * 78,
        *judgment_table(ranking),
        "",
        "  " + VCP_DEFECT_NOTE,
    ]
    L += [
        "",
        "제외 — 왜 이 종목이 위에 없나 (전부 표기 · CLAUDE.md §2)",
        *excluded_lines(excluded),
        "",
    ]
    L.append("상세 (관찰 지표 · 선정에 쓰이지 않는다): #순위 · 종합 = 0.40·S̃ + 0.40·T̃ + 0.20·M̃ ·")
    L.append("  바벨 라벨 · 틸데 = 테마 내 백분위")
    L.append("-" * 78)
    if ranking.empty:
        L.append("  적격 종목 없음")
    for tk, r in ranking.iterrows():
        L.extend(_stock_block(str(tk), r, fs.theme, str(r["group"])))
        L.append("")
    L.append(
        "이 표는 측정값이다. 투자 조언이 아니며 집행은 사람이 한다. "
        "성과 수치는 없다 (CLAUDE.md §7·§8)."
    )
    return "\n".join(L)
