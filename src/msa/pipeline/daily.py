"""일간 후보 다이제스트 — `msa run daily` (`docs/09` §1 일간 행).

주인의 요구는 "오늘의 종목을 보고 싶다 — 무슨 먹을거리가 올라오는지 매일 보고, 그중에서
고른다" 이다. **월간이 결정 케이던스라는 사실은 바뀌지 않는다** — 이 명령은 읽기 전용
후보 뷰다: 스캔(캐시 덕에 ~12초) → 상위 K 테마 선정(`select_themes` 재사용) → 테마별 L4
랭킹(`run_picks`, 스냅샷은 쓰지 않는다) → **직전 다이제스트와의 diff**(무엇이 새로 올라왔나)
→ 보유가 있으면 무효화 점검(`run_cadence_check(mode="daily")` — `msa check --daily` 와 같은
경로) → `state/daily/<asof>/digest.json`·`digest.md`·`report.txt`.

새 계산·새 임계값은 없다 (`CLAUDE.md` §1) — `top_k`(기본 8 = `docs/05` §1 의 K)와
`picks_per_theme`(기본 5)뿐이고, **5 는 표시 개수이지 선정 규칙이 아니다.** L4 의 선정은
2026-08-24 부터 **하드 제외 통과 종목 전부 · 테마 내 동일가중**이고, 다이제스트가 싣는
종합·순위·3축·바벨 라벨은 전부 **관찰 지표**다 (`docs/06` §6.1 ·
`journal/2026-08-24-l4-selection-retired.md`). 표시 순서를 K 로 잘라 쓰는 것은 이 명령이 정하는
바가 아니다. LLM 은 `research`(판별)와 `audit`(증거 트리아지)만 부르고, 종목은 결정론 계층이
고른다 (`CLAUDE.md` §4).

## 2026-08-24 — 다이제스트도 `msa picks` 와 **같은 모양**이다

테마마다 **논지 한 줄 + 무효화 조건 → 적격 종목 전부(판단 재료 표) → 제외와 사유** 순이다.
사용자가 못박은 역할 분담이 그 형태를 정한다: 시스템은 테마를 고르고 명단을 재료와 함께
내놓고, **최종 종목과 진입 시점은 사람이 차트를 보고 정한다.**

- `digest.json` 의 `picks` 는 이제 **적격 전부**다 (옛 판은 `picks_per_theme` 개까지였다).
  자르는 곳은 **표시하는 쪽**이다 — diff 의 "상위 N 신규"(`diff_digests(top_n=…)`)와
  텔레그램(`build_digest_alert`)이고, 텔레그램은 줄인 개수를 본문에 적는다.
- 표의 열은 `l4.picks.TABLE_HEADERS` 를 그대로 쓰고 칸 포맷도 `judgment_cells` 하나를 쓴다 —
  같은 종목이 리포트와 다이제스트에서 다른 숫자로 보이지 않게.
- 유동성·저가 감점이 꺼져 있다는 사실(`axes.disabled_penalty_note`)과 `vcp_base` 의 결함
  (`l4.picks.VCP_DEFECT_NOTE`)이 md·텔레그램 양쪽에 적힌다. **새 임계·새 계산은 없다.**

정직성: L1 점수는 약하고 겨우 검증된 신호다 — 복합 점수의 예측력은 관문에서 0 에
가까웠고 C 블록만 일했다 (`docs/backtest-l1.md` §12 · `docs/02` §7.1). 다이제스트 머리에
그 사실을 적는다. **이것은 후보 목록이지 투자 권유가 아니다** (`CLAUDE.md` §8) — 문구는
`ops/alerts.assert_wording_ok` 의 규약을 따른다.

실패 규약은 월간과 같다: 스캔 실패 = 중단(exit 1), 테마별 picks 실패는 격리·보고,
점검 실패는 보고. 트리아지 뒤 블록(수급·레짐·종목 노트·트리아지·리스크·관문 체인)과
다이제스트 알림도 하나씩 격리하고, 실패는 단계 행과 `digest["failed_blocks"]` 에 남는다
(#34). 단계 표는 어떻게 끝나든 쓴다. `write=False` 면 `state/` 에 아무것도 쓰지
않는다 — 이 파이프라인의 모든 단계가 `write=False` 로 돌 수 있어 샌드박스가 필요 없다.
diff 의 기준(직전 다이제스트)은 어느 경우든 실제 `state/daily/` 에서 읽는다 (읽기는
부작용이 아니다).

텔레그램: **`send` 가 이 실행의 모든 발신을 지배한다** — 다이제스트 요약뿐 아니라 보유 점검이
만든 알림(무효화·사다리·TP·시간스탑·Tier-2)까지다. `send=False`(CLI 기본 = `--send` 없음)면
어느 채널로도 나가지 않고 `alerts.json` 만 남는다(`suppressed`). `send=True` + `write=True` 일
때만 "오늘 새로 올라온 것" + 테마 요약을 `AlertKind.DAILY_DIGEST` 로 `deliver` 에 태운다 —
환경변수 둘 다 없으면 "not configured" (기존 규약 그대로). `write=False` 면 보내지 않는다 —
`deliver` 는 `alerts.json` 을 쓰는 계약이라서다 (그 사실을 리포트에 적는다).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Container, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from msa import triage as triage_mod
from msa.config import REPO_ROOT, Paths, paths, rel
from msa.io import write_snapshot
from msa.l1.scan import ScanResult, asof_note, run_scan, scan_dirs, write_scan_snapshot
from msa.l1.scoreboard import BLOCKS
from msa.l4 import axes
from msa.l4.picks import (
    JUDGMENT_COLUMNS,
    TABLE_HEADERS,
    VCP_DEFECT_NOTE,
    PicksResult,
    judgment_cells,
    run_picks,
)
from msa.ops.alerts import Alert, AlertKind, deliver, format_alert
from msa.ops.check import CheckReport
from msa.pipeline.run import (
    RunError,
    RunReport,
    StepResult,
    ThemeSelection,
    _asof_str,
    _err,
    _skip_rest,
    _Timer,
    run_cadence_check,
    scan_step_result,
    select_themes,
    write_run_files,
)
from msa.thesis import NO_THESIS_NOTE, all_theses, thesis_head

if TYPE_CHECKING:
    from msa.l2.regime import Pick

log = logging.getLogger(__name__)

#: 일간 단계 (순서 = 실행 순서 = 리포트 순서).
#: 단계 이름. `readme` 는 2026-08-25 에 붙었다 — README 의 "오늘의 결론" 블록 갱신.
#: 실패해도 다이제스트를 죽이지 않지만 **단계로 세어 결과를 보고한다** (`CLAUDE.md` §2).
DAILY_STEPS: tuple[str, ...] = (
    "scan",
    "select",
    "picks",
    "diff",
    "check",
    "digest",
    # 판별은 다이제스트 **뒤**에 온다 — 무엇을 판별할지는 순위와 기존 판정이 다 나와야
    # 정해지기 때문이다. 새로 편입 가능이 나오면 판정을 갱신하고 다이제스트를 다시 쓴다.
    "research",
    "audit",
    # 트리아지는 **실사 뒤**다 — J 축이 `evidence_audit` 을 읽으므로, 앞에 두면 오늘
    # 실사한 결과가 오늘 점수에 안 들어간다 (스펙 §5.1.3).
    "triage",
    "readme",
)

#: 다이제스트 머리 한 줄 — 모든 산출물(md·txt·텔레그램)이 같은 사실에서 시작한다.
HONESTY_HEADER = (
    "측정값·후보 목록 — 투자 조언 아님; L1 점수 예측력 약함(docs/02 §7.1); "
    "L4 선정 = 하드 제외 통과 전부·동일가중, 종합·순위·바벨은 관찰 지표(docs/06 §6.1)."
)

#: 텔레그램 본문 상한 (Telegram sendMessage 한도 4096 — 여유를 둔다).
TELEGRAM_MAX_CHARS = 4000

#: 다이제스트에 싣는 종목당 랭킹 열 — **`l4.picks.JUDGMENT_COLUMNS` 전부** + 관찰 지표.
#: 2026-08-24: 판단 재료(시총·ND/EBITDA+basis·런웨이·**52주 고점 대비**·RS·Stage2/50d/VCP)가
#: 여기 없어서 다이제스트가 `msa picks` 보다 적게 보여 주고 있었다. 계산은 이미 다 돼 있었다 —
#: 옮겨 싣기만 한다. 어떤 판정도 이 목록을 읽지 않는다.
PICK_COLUMNS: tuple[str, ...] = (
    "rank",
    "group",
    "barbell_obs",
    "composite",
    "composite_partial",
    "s_pct",
    "t_pct",
    "m_pct",
    "s_partial",
    *JUDGMENT_COLUMNS,
)

#: `PICK_COLUMNS` 중 문자열 · 불리언 열 (나머지는 수치). 형을 여기서 한 번만 정한다.
_PICK_TEXT: frozenset[str] = frozenset(
    {
        "group",
        "barbell_obs",
        "penalties",
        "red_flags",
        "name",
        "nd_basis",
        # `survival_unjudged` 는 `l4.axes.survival_unjudged_reason` 이 내는 한글
        # 사유 문자열이다(판정 통과면 `""`) — 수치 열로 두면 `_num()` 이
        # `pd.to_numeric` 으로 항상 NaN→None 을 내서 `triage.clarity` 의 미판정
        # 페널티가 절대 걸리지 않는다 (2026-09 리뷰).
        "survival_unjudged",
    }
)
_PICK_BOOL: frozenset[str] = frozenset(
    {"stage2", "above_50d", "vcp_base", "s_partial", "composite_partial"}
)


# ---------------------------------------------------------------- 결과


@dataclass
class DailyResult:
    """`run_daily` 의 결과 — 단계 장부(`report`) + 다이제스트(기계 `digest` · 사람 `digest_md`).

    Attributes:
        report: 단계별 결과 장부. 종료코드도 여기서 나온다.
        digest: 기계용 다이제스트 dict (`digest.json` 의 내용). 스캔 실패면 빈 dict.
        digest_md: 사람용 다이제스트 마크다운 (`digest.md`·`report.txt` 본문).
        out_dir: 다이제스트를 쓴 디렉터리. `write=False` 거나 스캔 실패면 None.
        scan: L1 스캔 결과 (`ScanResult`). 스캔 실패면 None.
        selection: 테마 선정 결과. 스캔 실패면 None.
        picks: 테마 → L4 랭킹 결과. picks 가 실패한 테마는 키가 없다.
        check: 보유 점검 보고. 보유가 없거나 점검이 실패하면 None.
        telegram: 다이제스트 발신 상태 문자열 (`DeliveryStatus`). 보내지 않았으면 None.
    """

    report: RunReport
    digest: dict[str, Any] = field(default_factory=dict)
    digest_md: str = ""
    out_dir: Path | None = None
    scan: Any = None
    selection: ThemeSelection | None = None
    picks: dict[str, PicksResult] = field(default_factory=dict)
    check: CheckReport | None = None
    telegram: str | None = None  # DeliveryStatus 문자열 · None = 보내지 않음

    @property
    def exit_code(self) -> int:
        """단계 장부의 종료코드 (`RunReport.exit_code`)."""
        return self.report.exit_code


# ---------------------------------------------------------------- 직전 다이제스트 · diff


def previous_digest(daily_root: Path, asof_s: str) -> tuple[str, dict[str, Any]] | None:
    """`state/daily/<date < asof>/digest.json` 의 최신 → (날짜, 내용). 없으면 None (첫 실행).

    Args:
        daily_root: 일간 다이제스트 루트 (`state/daily`).
        asof_s: 기준일 ISO 문자열. 이 날짜보다 앞선 것만 본다 (같은 날 제외).

    Returns:
        (직전 다이제스트 날짜 ISO 문자열, `digest.json` 내용). 기준이 없으면 None.

    Raises:
        RunError: 가장 최근 직전 다이제스트를 읽거나 파싱하지 못했을 때 (건너뛰지 않는다).
    """
    import json

    for d, p in reversed(scan_dirs(daily_root)):
        f = p / "digest.json"
        if d.isoformat() < asof_s and f.exists():
            try:
                return d.isoformat(), json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:  # 깨진 기준은 건너뛰지 않고 그 사실이 남게 던진다
                raise RunError(f"직전 다이제스트를 읽을 수 없다 ({f}): {e}") from e
    return None


def _theme_names(themes: list[dict[str, Any]], *, scoreboard_only: bool) -> list[str]:
    """테마 항목 목록에서 테마 이름만 입력 순서대로 뽑는다.

    Args:
        themes: 다이제스트의 테마 항목 목록 (`theme`·`source` 키).
        scoreboard_only: 참이면 `source == "scoreboard"` 인 항목만 (지정 테마 제외).

    Returns:
        테마 이름 목록.
    """
    return [
        str(t["theme"]) for t in themes if not scoreboard_only or t.get("source") == "scoreboard"
    ]


def diff_digests(
    cur_themes: list[dict[str, Any]],
    prev: tuple[str, dict[str, Any]] | None,
    *,
    baseline_error: str | None = None,
    top_n: int = 5,
) -> dict[str, Any]:
    """직전 다이제스트와의 변화 — 테마의 진입/이탈/순위 이동 + 테마별 종목의 신규 상위 N ·
    신규 하드 제외 · 신규 통과. 첫 실행이면 `first_run: true` ("기준일 없음, 전부 신규").

    `baseline_error` 는 **직전 기준이 있었는데 읽지 못한 경우**다 (`previous_digest` 가 던진
    사유). 이때는 첫 실행이 아니다 — `first_run: false` · `baseline_broken: <사유>` 로 두고
    diff 를 내지 않는다. "첫 실행 — 전부 신규" 로 둔갑시키면 그날 diff 전체가 거짓이 된다
    (`CLAUDE.md` §2).

    Args:
        cur_themes: 오늘 다이제스트의 테마 항목 목록 (`_theme_entry` 산출).
        prev: `previous_digest` 의 결과 (날짜, 내용). None 이면 첫 실행.
        baseline_error: 직전 기준을 읽지 못한 사유. 주어지면 `prev` 보다 우선한다.
        top_n: "상위 N 신규" 를 볼 종목 수 — 각 테마 `picks` 의 앞 N 개.

    Returns:
        `first_run`·`baseline_broken`·`prev_asof`·`themes_entered`·`themes_left`·
        `rank_moves`(+N = N 계단 상승)·`stocks`(테마별 신규 목록) 키의 dict.
        첫 실행이거나 기준이 손상됐으면 `note` 키가 붙는다.
    """
    if baseline_error is not None:
        return {
            "first_run": False,
            "baseline_broken": baseline_error,
            "prev_asof": None,
            "themes_entered": [],
            "themes_left": [],
            "rank_moves": {},
            "stocks": {},
            "note": f"직전 기준 다이제스트 손상 — 오늘 diff 를 내지 않았다: {baseline_error}",
        }
    if prev is None:
        return {
            "first_run": True,
            "baseline_broken": None,
            "prev_asof": None,
            "themes_entered": _theme_names(cur_themes, scoreboard_only=True),
            "themes_left": [],
            "rank_moves": {},
            "stocks": {},
            "note": "기준일 없음, 전부 신규",
        }
    prev_asof, prev_digest = prev
    prev_themes: list[dict[str, Any]] = list(prev_digest.get("themes", []))
    prev_by_name = {str(t["theme"]): t for t in prev_themes}

    cur_sb = _theme_names(cur_themes, scoreboard_only=True)
    prev_sb = set(_theme_names(prev_themes, scoreboard_only=True))
    entered = [t for t in cur_sb if t not in prev_sb]
    left = sorted(prev_sb - set(cur_sb))

    rank_moves: dict[str, int] = {}
    for t in cur_themes:
        name = str(t["theme"])
        p = prev_by_name.get(name)
        if p is None or t.get("rank") is None or p.get("rank") is None:
            continue
        delta = int(p["rank"]) - int(t["rank"])  # +N = N 계단 상승
        if delta:
            rank_moves[name] = delta

    stocks: dict[str, dict[str, list[str]]] = {}
    for t in cur_themes:
        name = str(t["theme"])
        p = prev_by_name.get(name)
        if p is None:
            continue  # 테마 자체가 신규 — themes_entered 가 말한다
        # `picks` 는 2026-08-24 부터 적격 **전부**다 — "상위 N" 은 여기서 앞 N 개로 정의한다.
        # 옛 다이제스트의 `picks` 는 이미 N 개였으므로 앞 N 개를 취해도 같은 집합이다.
        cur_top = [str(x["ticker"]) for x in t.get("picks", [])[:top_n]]
        prev_top = {str(x["ticker"]) for x in p.get("picks", [])[:top_n]}
        cur_elig = set(map(str, t.get("eligible_tickers", [])))
        prev_elig = set(map(str, p.get("eligible_tickers", [])))
        cur_hard = set(map(str, t.get("hard_excluded_tickers", [])))
        prev_hard = set(map(str, p.get("hard_excluded_tickers", [])))
        row = {
            "new_in_top": [x for x in cur_top if x not in prev_top],
            "newly_hard_excluded": sorted(cur_hard - prev_hard),
            "newly_passing": sorted(cur_elig - prev_elig),
        }
        if any(row.values()):
            stocks[name] = row
    return {
        "first_run": False,
        "baseline_broken": None,
        "prev_asof": prev_asof,
        "themes_entered": entered,
        "themes_left": left,
        "rank_moves": rank_moves,
        "stocks": stocks,
    }


# ---------------------------------------------------------------- 테마 항목 구성


def _num(v: Any) -> float | None:
    """값을 float 로 바꾼다. 숫자로 읽을 수 없거나 결측이면 None.

    Args:
        v: 임의의 스칼라 (`pd.to_numeric(errors="coerce")` 로 변환한다).

    Returns:
        float 값 또는 None.
    """
    x = pd.to_numeric(v, errors="coerce")
    return None if pd.isna(x) else float(x)


def _sb_row(sb: pd.DataFrame, theme: str) -> pd.Series | None:
    """스코어보드에서 테마의 행을 꺼낸다. 인덱스가 중복이면 첫 행.

    Args:
        sb: 테마를 인덱스로 둔 L1 스코어보드 표.
        theme: 테마 id.

    Returns:
        그 테마의 행. 스코어보드에 없으면 None.
    """
    if theme not in sb.index:
        return None
    got = sb.loc[theme]
    return got.iloc[0] if isinstance(got, pd.DataFrame) else got


def _pick_rows(ranking: pd.DataFrame) -> list[dict[str, Any]]:
    """적격 종목 **전부**를 관찰 순위 순으로 (2026-08-24). 잘라 담지 않는다 — 이 목록이 명단이다.

    잘라 내는 곳은 표시하는 쪽이다: 텔레그램은 길이 제한이 있어 앞에서 몇 개만 싣고 **몇 개를
    줄였는지 본문에 적는다**(`build_digest_alert`), diff 의 "상위 N 신규" 도 앞 N 개만 본다
    (`diff_digests(top_n=...)`). 그래야 무엇이 잘렸는지가 산출물에 남는다 (`CLAUDE.md` §2).

    Args:
        ranking: L4 `PicksResult.ranking` (티커 인덱스, `PICK_COLUMNS` 열 일부).

    Returns:
        종목당 dict 목록 — `ticker` + `PICK_COLUMNS`. 문자열 열의 결측은 `""`,
        불리언·수치 열의 결측은 None, `rank` 는 int.
    """
    rows: list[dict[str, Any]] = []
    for tk, r in ranking.iterrows():
        row: dict[str, Any] = {"ticker": str(tk)}
        for c in PICK_COLUMNS:
            v = r.get(c)
            if c in _PICK_TEXT:
                row[c] = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)
            elif c in _PICK_BOOL:
                row[c] = None if v is None or v is pd.NA or pd.isna(v) else bool(v)
            elif c == "rank":
                row[c] = None if v is None or pd.isna(v) else int(v)
            else:
                row[c] = _num(v)
        rows.append(row)
    return rows


def _theme_entry(
    theme: str,
    sel: ThemeSelection,
    sb: pd.DataFrame,
    res: PicksResult | None,
    err: str | None,
    asof: str,
) -> dict[str, Any]:
    """다이제스트의 테마 항목 하나 — 스코어보드 값, L4 명단·제외 사유, 논지 머리.

    제외 행이 있는데 `stage` 열이 없으면 제외 명단을 싣지 못한 사실을 경고 로그로 남긴다.

    Args:
        theme: 테마 id.
        sel: 테마 선정 결과 (순위·플래그·지정 여부를 읽는다).
        sb: L1 스코어보드 표 (점수·pool·블록 백분위를 읽는다).
        res: 그 테마의 L4 랭킹 결과. picks 가 실패했으면 None.
        err: picks 실패 사유. 성공이면 None.
        asof: 기준일 ISO 문자열. 이 날짜 이하의 최신 논지만 붙인다 (PIT).

    Returns:
        테마 항목 dict (`theme`·`source`·`rank`·`score`·`pool`·`flags`·`blocks`·
        `picks`·`eligible_tickers`·`hard_excluded_tickers`·`excluded`·`picks_error`·
        `new_since_prev`·`thesis`).
    """
    row = _sb_row(sb, theme)
    entry: dict[str, Any] = {
        "theme": theme,
        "source": "extra" if theme in sel.extra else "scoreboard",
        "rank": sel.ranks.get(theme),
        "score": None if row is None else _num(row.get("score")),
        "pool": None if row is None else _num(row.get("pool")),
        "flags": list(sel.flags.get(theme, ())),
        "blocks": {}
        if row is None
        else {f"{b}_pct": _num(row.get(f"{b}_pct")) for b in BLOCKS if f"{b}_pct" in row.index},
        "picks": [],
        "eligible_tickers": [],
        "hard_excluded_tickers": [],
        # 제외 **사유** — "왜 이 종목이 명단에 없나" 를 다이제스트만 보고도 답할 수 있어야 한다
        # (2026-08-24). 티커만 있던 자리에 사유가 붙었고, 어떤 판정도 바뀌지 않았다.
        "excluded": [],
        "picks_error": err,
        "new_since_prev": False,  # diff 단계가 채운다
    }
    if res is not None:
        rk = res.ranking
        ex = res.excluded
        entry["picks"] = _pick_rows(rk)
        entry["eligible_tickers"] = [str(t) for t in rk.index]
        if len(ex) and "stage" not in ex.columns:
            # 제외 행이 있는데 `stage` 가 없으면 사유를 통째로 버리게 된다 — 조용히 버리지
            # 않는다 (`CLAUDE.md` §2). L4 산출물 계약이 바뀐 신호다.
            log.warning(
                "%s: 제외 %d행에 stage 열이 없어 제외 명단을 싣지 못했다 (열: %s)",
                theme,
                len(ex),
                list(ex.columns),
            )
        if len(ex) and "stage" in ex.columns:
            entry["hard_excluded_tickers"] = [
                str(t) for t in ex.index[ex["stage"] == "hard_filter"]
            ]
            entry["excluded"] = [
                {"ticker": str(t), "stage": str(r["stage"]), "reason": str(r["reason"])}
                for t, r in ex.iterrows()
            ]
    # 논지 — picks 가 실패해도 붙는다 (논지는 L3 의 산출이고 L4 실패와 무관하다).
    # asof 는 호출자가 준다: 그 날짜 **이하**의 최신 논지만 찾는다 (PIT 규약).
    head = thesis_head(theme, asof)
    entry["thesis"] = {
        "found": head.found,
        "source": head.source or None,
        "claim": head.claim or None,
        "invalidations": list(head.invalidations),
        # `gate` 와 `portfolio_eligible` 은 다른 값이다 — `passed` 이면서 편입 불가인 경우가
        # 흔하다(확신도 기준선 미달). 둘을 같이 실어야 읽는 쪽이 혼동하지 않는다.
        "gate": head.gate,
        "portfolio_eligible": head.eligible,
        "trusted": head.trusted,
        "cycle_confidence": head.cycle_confidence,
        "lines": head.lines(),
    }
    return entry


# ---------------------------------------------------------------- 렌더링 (digest.md)


def _arrow(theme: str, diff: dict[str, Any]) -> str:
    """`변화` 칸 — 신규 진입 `NEW`, 순위 이동 `▲N`/`▼N`, 그 외 `=`.

    Args:
        theme: 테마 id.
        diff: `diff_digests` 의 결과.

    Returns:
        변화 표시 문자열.
    """
    if theme in diff.get("themes_entered", []):
        return "NEW"
    d = diff.get("rank_moves", {}).get(theme)
    if d is None:
        return "="
    return f"▲{d}" if d > 0 else f"▼{-d}"


def _f2(v: Any) -> str:
    """수치를 소수 둘째 자리 문자열로 쓴다. None 이면 `—`.

    Args:
        v: 수치 또는 None.

    Returns:
        `"0.12"` 꼴 문자열 또는 `"—"`.
    """
    return "—" if v is None else f"{float(v):.2f}"


def _clip(s: str, n: int) -> str:
    """길이 제한이 있는 채널(텔레그램)용 축약 — 자른 자리에 `…` 를 남긴다.

    Args:
        s: 원문. 거짓 값은 빈 문자열로 본다. 연속 공백·줄바꿈은 한 칸으로 접는다.
        n: 최대 글자 수 (`…` 포함).

    Returns:
        공백을 접고 `n` 자 이하로 줄인 문자열.
    """
    t = " ".join(str(s or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _md_cell(s: str) -> str:
    """마크다운 표 칸 — `|` 만 이스케이프한다 (감점 문자열에 `[`·`]` 가 들어 있어도 그대로 둔다).

    Args:
        s: 칸 문자열.

    Returns:
        `|` 를 이스케이프한 문자열.
    """
    return s.replace("|", "\\|")


def roster_table_md(picks: list[dict[str, Any]], new_top: set[str]) -> list[str]:
    """테마의 명단 — `msa picks` 리포트와 **같은 열**(`l4.picks.TABLE_HEADERS`)의 마크다운 표.

    칸 포맷은 `l4.picks.judgment_cells` 하나를 쓴다. 다이제스트가 자기 포맷을 따로 들면 같은
    종목이 두 산출물에서 다른 숫자로 보인다.

    Args:
        picks: 테마 항목의 `picks` 목록 (`_pick_rows` 산출).
        new_top: "상위 N 신규" 티커 집합 — `변화` 열에 `NEW` 를 단다.

    Returns:
        마크다운 표 줄 목록. 종목이 없으면 `["- 적격 종목 0"]`.
    """
    if not picks:
        return ["- 적격 종목 0"]
    heads = [*TABLE_HEADERS, "변화"]
    out = [
        "| " + " | ".join(heads) + " |",
        "|" + "|".join("---" for _ in heads) + "|",
    ]
    for p in picks:
        tk = str(p["ticker"])
        cells = [_md_cell(c) for c in judgment_cells(tk, p)]
        out.append("| " + " | ".join([*cells, "NEW" if tk in new_top else ""]) + " |")
    return out


def excluded_lines_md(ex: list[dict[str, Any]], theme: str = "<theme>") -> list[str]:
    """제외와 사유 — 명단 **아래**에 붙는다. "왜 이 종목이 없나" 를 다이제스트만 보고 답할 수 있게.

    하드 필터 제외는 **한 줄씩 사유와 함께** 적는다 — 런웨이·부채 같은 판단 재료가 거기 있다.

    상장 단계 제외(폐지·가격 없음)는 **수와 사유만** 적고 티커 전문은 `excluded.csv` 로 넘긴다
    (2026-08-25). 예전에는 티커를 한 줄에 전부 나열했는데, `media_streaming` 만 160종목이라
    다이제스트 24KB 중 대부분이 `TWX`·`VIAB` 같은 폐지 티커 문자열이었고 정작 봐야 할
    hard_filter 사유가 그 사이에 묻혔다. **수와 경로를 적으면 절단이 아니다** (`CLAUDE.md` §2 는
    "잘린 것을 표시하라" 이지 "전문을 인라인하라" 가 아니다).

    Args:
        ex: 테마 항목의 `excluded` 목록 (`ticker`·`stage`·`reason`).
        theme: `excluded.csv` 경로 안내에 넣을 테마 id.

    Returns:
        빈 줄로 시작하는 마크다운 줄 목록. 제외가 없으면 `["", "제외 0"]`.
    """
    if not ex:
        return ["", "제외 0"]
    listing = [x for x in ex if x.get("stage") == "listing"]
    rest = [x for x in ex if x.get("stage") != "listing"]
    out = ["", f"제외 {len(ex)} — 왜 이 종목이 위에 없나:"]
    out += [f"- `{x['ticker']}` [{x['stage']}] {x['reason']}" for x in rest]
    if listing:
        why = sorted({str(x["reason"]) for x in listing})
        out.append(
            f"- [listing] {len(listing)}종목 ({' · '.join(why)}) — 티커 전문은 "
            f"`state/picks/<date>/{theme}/excluded.csv`"
        )
    return out


def new_item_lines(diff: dict[str, Any]) -> list[str]:
    """ "오늘 새로 올라온 것" — md 섹션과 텔레그램이 같은 줄을 쓴다. 사실의 나열이다.

    Args:
        diff: `diff_digests` 의 결과.

    Returns:
        사람이 읽는 줄 목록. 기준 손상·첫 실행이면 그 사실 한 줄, 변화가 없으면 빈 목록.
    """
    if diff.get("baseline_broken"):
        return [
            "직전 기준 다이제스트 손상 — 오늘 변화(diff)를 내지 않았다 "
            f"({diff['baseline_broken']}). 첫 실행이 아니다"
        ]
    if diff.get("first_run"):
        return ["기준일 없음, 전부 신규 (첫 다이제스트)"]
    L: list[str] = []
    for t in diff.get("themes_entered", []):
        L.append(f"테마 상위 K 진입: {t}")
    for t in diff.get("themes_left", []):
        L.append(f"테마 상위 K 이탈: {t}")
    for t, d in diff.get("rank_moves", {}).items():
        L.append(f"순위 이동: {t} {'▲' if d > 0 else '▼'}{abs(d)}")
    for t, row in diff.get("stocks", {}).items():
        if row.get("new_in_top"):
            L.append(f"{t}: 상위 N 신규 {', '.join(row['new_in_top'])}")
        if row.get("newly_passing"):
            L.append(f"{t}: 하드 필터 신규 통과 {', '.join(row['newly_passing'])}")
        if row.get("newly_hard_excluded"):
            L.append(f"{t}: 신규 하드 제외 {', '.join(row['newly_hard_excluded'])}")
    return L


def _eligibility_cell(theme: dict[str, Any]) -> str:
    """상위 K 표의 `편입` 열. 순위표만 보고 사는 것을 막는 유일한 열이다.

    Args:
        theme: 테마 항목 dict (`thesis` 키를 읽는다).

    Returns:
        `판별 안 함`, `**가능** <확신도>` 또는 `불가 <확신도>`. 확신도가 없으면 `?`.
    """
    th = theme.get("thesis") or {}
    if not th.get("found"):
        return "판별 안 함"
    conf = th.get("cycle_confidence")
    c = f"{float(conf):g}" if isinstance(conf, int | float) else "?"
    return f"**가능** {c}" if th.get("portfolio_eligible") else f"불가 {c}"


def _conclusion_lines(digest: dict[str, Any]) -> list[str]:
    """다이제스트 머리의 결론. `readme_block._headline` 을 그대로 쓴다 — 같은 사실에서
    두 문서가 갈라지지 않게.

    Args:
        digest: 다이제스트 dict.

    Returns:
        인용 블록 결론 줄 + 결론이 가리키는 종목 표 줄(`_dip_lines`). 빈 줄로 끝난다.
    """
    from msa.ops.readme_block import _dip_lines, _headline, _triage_order

    verdict, detail = _headline(digest)
    out = [f"> **{verdict}**", ">", f"> {detail}", ""]
    # 결론이 가리키는 종목 표를 **여기에도** 싣는다. 예전에는 README 블록에만 있어서
    # 다이제스트만 읽는 사람에게는 결론이 가리키는 대상이 없었다 (2026-08-26).
    out += _dip_lines(list(digest.get("themes") or []), _triage_order(digest))
    return [*out, ""]


#: 구획 머리말 — 각 구획이 무엇인지 **매번 적는다.** 값만 있는 표는 오해를 만든다.
_PARTITION_HEADINGS = {
    "I-A": "구획 I-A · 지금 볼 자리 — 판별을 통과했고 눌려 있다",
    "I-B": "구획 I-B · 편입 가능 · 고점권 — 테마는 좋으나 지금 자리가 아니다",
    "II": "구획 II · 판별 대기 — 알고 있는 것이 있고 결론이 부정이다",
    "III": "구획 III · 판별 전 참고 — 아무것도 모른다. 후보가 아니다",
}


def sector_section_md(digest: dict[str, Any]) -> list[str]:
    """관문 체인 절. **리포트에서 가장 위에 온다** — 이것이 오늘의 결론이다.

    Args:
        digest: `sector` 블록(`_sector_block` 산출)이 붙은 다이제스트.

    Returns:
        `msa.sector.render_md` 의 마크다운 줄 목록. 관문 행이 없으면 빈 목록.
    """
    from msa import sector as sector_mod

    block = digest.get("sector") or {}
    rows = block.get("rows") or []
    if not rows:
        return []
    restored = [
        sector_mod.Row(
            str(r["theme"]),
            tuple(
                sector_mod.Result(str(g["key"]), bool(g["passed"]), str(g["why"]))
                for g in r["gates"]
            ),
        )
        for r in rows
    ]
    return sector_mod.render_md(restored)


def sector_verdict_md(digest: dict[str, Any]) -> list[str]:
    """**투자 판단** 절 — 리포트의 첫 절. 관문이 결론이고 나머지가 그 근거다.

    Args:
        digest: `sector` 블록(`_sector_block` 산출)이 붙은 다이제스트.

    Returns:
        `msa.sector.verdict_md` 의 마크다운 줄 목록. 관문 행이 없으면 빈 목록.
    """
    from msa import sector as sector_mod

    rows = (digest.get("sector") or {}).get("rows") or []
    if not rows:
        return []
    restored = [
        sector_mod.Row(
            str(r["theme"]),
            tuple(
                sector_mod.Result(str(g["key"]), bool(g["passed"]), str(g["why"]))
                for g in r["gates"]
            ),
        )
        for r in rows
    ]
    return sector_mod.verdict_md(restored)


def balance_section_md(digest: dict[str, Any]) -> list[str]:
    """수급 조사 절. **점수가 아니라 논지의 목록**이고, 없는 것을 없다고 적는다.

    Args:
        digest: `balance` 블록(`_balance_block` 산출)이 붙은 다이제스트.

    Returns:
        수급 절 마크다운 줄 목록. 요약 줄·누락 목록·읽지 못한 조사·합성 조사가 모두 없으면
        빈 목록.
    """
    block = digest.get("balance") or {}
    if not (
        block.get("lines")
        or block.get("missing")
        or block.get("unreadable")
        or block.get("synthetic")
    ):
        return []
    out = ["", "## 수급 균형 — 수요 나누기 공급 (읽는 문서 · 점수 아님)", ""]
    out += [f"- {ln}" for ln in (block.get("lines") or [])]
    out += [
        f"- **`{t}` 조사를 읽지 못했다** ({why}) — 조사가 없는 것이 아니라 파일이 깨졌다."
        for t, why in sorted((block.get("unreadable") or {}).items())
    ]
    if block.get("synthetic"):
        names = " · ".join(f"`{t}`" for t in block["synthetic"])
        out.append(
            f"- **합성(--dry-run) 문서뿐이라 판정에 쓰지 않았다 ({len(block['synthetic'])}건): "
            f"{names}** — 조사가 아니다. 지우거나 `msa balance <theme>` 으로 실제 조사를 돌린다."
        )
    if block.get("missing"):
        names = " · ".join(f"`{t}`" for t in block["missing"])
        out += [
            "",
            f"- **조사 없음: {names}** — 안 했다는 뜻이지 수급이 중립이라는 뜻이 아니다. "
            "`msa balance` 로 회전을 돌린다.",
        ]
    out.append("")
    return out


def triage_section_md(digest: dict[str, Any]) -> list[str]:
    """구획별 트리아지 표.

    **구획 간 정렬은 하지 않는다** — 백분위가 구획별로 따로 매겨지므로 I-B 의 값이
    I-A 보다 커질 수 있다 (스펙 §6). 그래서 표를 구획마다 끊어 낸다: 한 표에 담으면
    비교 가능한 것처럼 보인다.

    Args:
        digest: `triage` 블록과 (있으면) `risk` 블록이 붙은 다이제스트.

    Returns:
        구획별 표·주석·리스크 경고 줄 목록. 트리아지 행이 없으면 빈 목록.
    """
    block = digest.get("triage") or {}
    rows = block.get("rows") or []
    if not rows:
        return []
    out = ["", "## 트리아지 — 읽는 순서", "", str(block.get("claim_note", "")), ""]
    fake = digest.get("stock_notes_synthetic") or []
    if fake:
        # 합성 노트는 J 에 안 들어갔다 — 그 사실이 표 앞에 있어야 J 를 읽을 수 있다 (#39)
        out += [
            f"- **합성(--dry-run) 종목 노트 {len(fake)}건은 J 에 넣지 않았다**: "
            + " · ".join(f"`{t}`" for t in fake)
            + " — 지우거나 `msa stock-notes --refresh` 로 다시 돌린다.",
            "",
        ]
    broken = digest.get("stock_notes_unreadable") or []
    if broken:
        out += [
            f"- **읽지 못한 종목 노트 {len(broken)}건 — J 에 반영되지 않았다**: "
            + " · ".join(f"`{t}`" for t in broken),
            "",
        ]
    for part in triage_mod.PARTITION_ORDER:
        group = [r for r in rows if r.get("partition") == part]
        if not group:
            continue
        out += [
            f"### {_PARTITION_HEADINGS.get(part, part)} ({len(group)})",
            "",
            "| triage | 종목 | 테마 | J | C | R |",
            "|---:|---|---|---:|---:|---:|",
        ]
        for r in group:
            score = "—" if r.get("triage") is None else f"{r['triage']:.3f}"
            j = "—" if r.get("j") is None else f"{r['j']:.3f}"
            out.append(
                f"| {score} | `{r['ticker']}` | `{r['theme']}` | "
                f"{j} | {r['c']:.2f} | {r['r']:.2f} |"
            )
        notes = {str(r.get("note")) for r in group if r.get("note")}
        if notes:
            out += ["", *(f"- {n}" for n in sorted(notes))]
        # 리스크 경고(P4)는 **그 구획 표 바로 아래**에 붙는다 — 따로 절을 만들면 표를
        # 본 사람이 경고를 못 보고 지나간다.
        review = ((digest.get("risk") or {}).get("partitions") or {}).get(part) or {}
        warns = review.get("warnings") or []
        if warns:
            out += ["", *(f"- ⚠ {w['text']}" for w in warns)]
        if review.get("deferred"):
            out += [
                "",
                "- PM 슬롯 밖으로 **미룬 것** (지운 것이 아니다): "
                + " · ".join(f"`{t}`" for t in review["deferred"]),
            ]
        out.append("")
    return out


def failed_blocks_md(digest: dict[str, Any]) -> list[str]:
    """만들지 못한 블록의 경고 — **빈 절이 "해당 없음" 으로 읽히지 않게** (#34).

    Args:
        digest: `failed_blocks`(블록 이름 → 사유)가 있을 수 있는 다이제스트.

    Returns:
        인용 블록 경고 줄 목록. 실패한 블록이 없으면 빈 목록.
    """
    failed = digest.get("failed_blocks") or {}
    if not failed:
        return []
    out = [
        "",
        "> ⚠ **다음 블록을 만들지 못했다 — 아래의 빈 절은 해당 없음이 아니라 못 만든 것이다.** "
        "사유는 `state/runs/<asof>/daily-run.json` 에도 있다.",
        ">",
    ]
    out += [f"> - `{k}`: {v}" for k, v in failed.items()]
    return [*out, ""]


def render_digest_md(digest: dict[str, Any]) -> str:
    """사람용 다이제스트 — 머리에 정직성 한 줄, 상위 K 표, 테마별 상위 N 한 줄씩, 새로 올라온
    것, 보유 점검 요약, "고르면 다음".

    Args:
        digest: `run_daily` 가 만든 다이제스트 dict (`diff`·`themes`·`scan`·`params` 필수).

    Returns:
        `digest.md` 본문 문자열.
    """
    diff = digest["diff"]
    themes: list[dict[str, Any]] = digest["themes"]
    L = [
        f"# 일간 후보 다이제스트 · {digest['asof']}",
        "",
        # 결론이 먼저다. **README 와 같은 함수**를 쓴다 — 두 산출물이 다른 결론을 말하는 것을
        # 구조적으로 막는다 (2026-08-25 검토 지적: "결론을 모르겠다").
        *_conclusion_lines(digest),
        HONESTY_HEADER,
        "",
        # 제목의 날짜는 요청한 날짜다 — 데이터가 그보다 이전이면 **바로 여기서** 말한다.
        *([f"> **{asof_note(digest['scan'])}**", ""] if digest["scan"].get("asof_clamped") else []),
        *([f"> {digest['scan']['store_note']}", ""] if digest["scan"].get("store_note") else []),
        # 낡은 매크로 레짐을 오늘 판정처럼 R 축에 곱하고 있으면 여기서 말한다 (#38)
        *regime_warning_md(digest),
        f"스캔 기준일 {digest['scan'].get('asof')} (스토어 {digest['scan'].get('store_end')}) · "
        "기준 다이제스트 "
        + (
            f"손상 — 읽지 못했다 ({diff['baseline_broken']}). 오늘 diff 없음 (첫 실행이 아니다)"
            if diff.get("baseline_broken")
            else (diff.get("prev_asof") or "없음 (첫 실행 — 전부 신규)")
        ),
        *failed_blocks_md(digest),
        # **투자 판단이 맨 앞이다.** 관문 체인이 결론이고 아래 표들은 그 근거다 —
        # 근거를 먼저 놓으면 투자자가 결론을 스스로 조립해야 한다.
        *sector_verdict_md(digest),
        f"## 상위 K={digest['params']['top_k']} 테마",
        "",
        "| 순위 | 테마 | 점수 | pool | **편입** | 플래그 | 변화 |",
        "|---:|---|---:|---:|---|---|---|",
    ]
    for t in themes:
        rank = "지정" if t["source"] == "extra" else ("—" if t["rank"] is None else str(t["rank"]))
        L.append(
            f"| {rank} | {t['theme']} | {_f2(t['score'])} | {_f2(t['pool'])} | "
            f"{_eligibility_cell(t)} | {', '.join(t['flags']) or '—'} | "
            f"{_arrow(t['theme'], diff)} |"
        )
    dem = digest.get("demoted") or []
    if dem:
        who = ", ".join(
            f"{d['theme']}(스코어보드 #{d['rank']})" if d.get("rank") is not None else d["theme"]
            for d in dem
        )
        L += [
            "",
            f"위 표에 없는 테마 {len(dem)} — **소표본이라 뒤로 밀려 상위 K 에서 빠졌다**: {who}. "
            "소표본을 뒤로 미는 것은 선언된 동작이고(구성원이 `min_constituents` 미만이면 중앙값 "
            "통계를 믿을 수 없다), 스코어보드 `rank` 는 순수 점수 순이라 위 표의 순위가 1 부터 "
            "시작하지 않을 수 있다.",
        ]
    n = digest["params"]["picks_per_theme"]
    note = axes.disabled_penalty_note()
    L += [
        "",
        "## 테마별 명단",
        "",
        "테마마다 **논지 한 줄 + 무효화 조건 → 적격 종목 전부 → 제외와 사유** 순이다. "
        "명단이 판단 재료이고, **최종 종목과 진입 시점은 사람이 차트를 보고 정한다.**",
        "",
        "L4 의 선정은 **하드 제외를 통과한 적격 종목 전부 · 테마 내 동일가중**이다 "
        "(`docs/06` §5.1·§6.1 · `docs/15` §5). 표의 어느 열도, 표시 순서도 "
        "**선정에 쓰이지 않는다** — 순서는 관찰 순위다.",
        "",
        f"{VCP_DEFECT_NOTE}",
    ]
    if note:
        L += ["", note]
    L += ["", f"텔레그램 요약은 테마당 상위 {n} 종목만 싣는다 (줄인 수는 그 본문에 적힌다)."]
    for t in themes:
        blocks = t.get("blocks") or {}
        blocks_txt = " ".join(
            f"{b} {_f2(blocks.get(f'{b}_pct'))}" for b in BLOCKS if f"{b}_pct" in blocks
        )
        rank = (
            "지정" if t["source"] == "extra" else ("—" if t["rank"] is None else f"{t['rank']}위")
        )
        th = t.get("thesis") or {}
        # 제목에 편입 여부를 박는다. 괄호 안 다섯 항목 중 넷째로 묻히면 훑는 눈에 안 걸린다.
        if not th.get("found"):
            mark = " — 판별 안 함"
        elif not th.get("trusted", True):
            mark = " — **논지 신뢰 불가** (산출 주체 없음)"
        elif th.get("portfolio_eligible"):
            mark = " — **편입 가능**"
        else:
            mark = " — **편입 불가** (아래 명단은 관찰용)"
        head = f"### ■ {t['theme']}{mark}  (스코어보드 {rank} · {_arrow(t['theme'], diff)})"
        L += ["", head + (f"  {blocks_txt}" if blocks_txt else ""), ""]
        L += th.get("lines") or [f"논지: {NO_THESIS_NOTE}"]
        if t["picks_error"]:
            L += ["", f"- picks 실패: {t['picks_error']}"]
            continue
        new_top = _new_top_for(str(t["theme"]), t["picks"], diff)
        n_ok = len(t["eligible_tickers"])
        if th.get("found") and not th.get("portfolio_eligible"):
            L += [
                "",
                f"> ⚠ **이 테마는 편입 불가 판정을 받았다.** 아래 {n_ok}종목은 재무 하드 필터를",
                "> 통과했다는 **사실**일 뿐 후보가 아니다. 사려면 테마가 먼저 통과해야 한다.",
                "",
                f"하드필터 통과 {n_ok} 종목 (선정이 아니다):",
                "",
            ]
        elif not th.get("found"):
            L += [
                "",
                f"> ⚠ **이 테마는 판별을 거치지 않았다.** 아래 {n_ok}종목은 함정 여부가",
                "> 판정되지 않은 테마의 구성원이다 — `msa research` 로 판정을 먼저 받아라.",
                "",
                f"하드필터 통과 {n_ok} 종목 (선정이 아니다):",
                "",
            ]
        else:
            L += ["", f"하드필터 통과 {n_ok} 종목 전부 · 테마 내 동일가중:", ""]
        L += roster_table_md(t["picks"], new_top)
        L += excluded_lines_md(t.get("excluded") or [], t["theme"])
    L += sector_section_md(digest)
    L += triage_section_md(digest)
    L += balance_section_md(digest)
    L += ["", "## 오늘 새로 올라온 것", ""]
    news = new_item_lines(diff)
    L += [f"- {x}" for x in news] or ["- (없음)"]
    pc = digest.get("positions_check")
    if pc is not None:
        L += [
            "",
            "## 보유 점검",
            "",
            f"- 포지션 {pc['positions']} · 알림 {pc['alerts']} · 문제 {len(pc['problems'])} · "
            f"미체결 제안 {pc['unchecked']}"
            + (f" · 텔레그램 {pc['telegram']}" if pc.get("telegram") else ""),
        ]
        L += [f"- 문제: {x}" for x in pc["problems"]]
    L += [
        "",
        "## 고르면 다음",
        "",
        "- 테마를 골랐다면 `msa research <theme>` 또는 사람 논지(<dir>/<theme>.yaml) → "
        "`msa journal new --from` (무효화 조건 없는 논지는 저장되지 않는다, CLAUDE.md §5). "
        "결정 케이던스는 월간 그대로다 (`msa run monthly`).",
        "",
        HONESTY_HEADER + " 집행은 사람이 한다 (CLAUDE.md §8).",
        "",
    ]
    return "\n".join(L)


# ---------------------------------------------------------------- 텔레그램


#: 플래그 → 사람이 읽는 뜻. 알림에 쓴 플래그만 범례로 붙인다 (`docs/02` §9 · `docs/04` §3).
FLAG_MEANING: tuple[tuple[str, str], ...] = (
    ("SECULAR", "SECULAR = 사양산업일 수 있어 5축 게이트 통과를 입증해야 후보다 (docs/04 §3)"),
    (
        "소표본",
        "소표본 = 생존 구성원이 min_constituents 미만 — 중앙값 통계 신뢰 불가, 상위 K 에서 뒤로",
    ),
    ("풀 미달", "풀 미달 = A·B 자격(≥0.5) 미달 — 순위 없이 관찰 목록 (docs/02 §7.1)"),
    ("short_hist", "short_hist = 자기이력 7년 미만이라 백분위 대신 z-score 를 썼다"),
    (
        "axis1:data_missing",
        "axis1:data_missing = 물량 시계열이 없어 가치함정 축 1 을 계산하지 못했다",
    ),
    ("breadth_lead", "breadth_lead=Nm = 구성원 절반이 200일선을 지수보다 N개월 먼저 넘었다"),
    ("no_etf_proxy", "no_etf_proxy = 대조할 ETF 가 없어 자체지수 검증이 불가하다"),
    ("blocks_missing", "blocks_missing = 그 블록의 지표가 전부 없어 남은 가중치로 재정규화했다"),
)


#: 텔레그램 한 줄에 싣는 판단 재료 (`l4.picks.TABLE_HEADERS` 의 부분집합). 길이 제한이 있어
#: 전부는 못 싣는다 — 무엇을 실을지는 사람이 차트를 열기 전에 보는 순서다 (2026-08-24).
#: 잘린 열은 `digest.md` 의 같은 표에 전부 있고, 알림 본문이 그 경로를 적는다.
ALERT_CELLS: tuple[str, ...] = ("시총", "가격", "ADV20", "ND/EBITDA", "런웨이", "52wH", "RS")


def _alert_pick_line(p: dict[str, Any], new_top: Container[str] = ()) -> str:
    """알림용 종목 한 줄 — 사실만. 칸 포맷은 `judgment_cells` 하나를 쓴다 (리포트·md 와 같은 값).

    `new_top` 은 diff 가 만든 "상위 N 신규" 집합이다 — **행 자체에는 그 표시가 없다**
    (`PICK_COLUMNS` 는 랭킹 열만 담는다). md 표(`roster_table_md`)와 같은 근거를 쓴다.

    Args:
        p: 종목 dict (`_pick_rows` 산출).
        new_top: "상위 N 신규" 티커 집합. 들어 있으면 줄 끝에 `NEW` 를 단다.

    Returns:
        `티커 · 시총 … · 비고 · NEW` 꼴의 한 줄. 값이 없는 칸은 뺀다.
    """
    tk = str(p["ticker"])
    cells = dict(zip(TABLE_HEADERS, judgment_cells(tk, p), strict=True))
    bits = [tk]
    bits += [f"{h} {cells[h]}" for h in ALERT_CELLS if cells.get(h) not in (None, "", "n/a")]
    if cells.get("비고"):
        bits.append(cells["비고"])
    if tk in new_top:
        bits.append("NEW")
    return " · ".join(bits)


def _new_top_for(theme: str, picks: list[dict[str, Any]], diff: dict[str, Any]) -> set[str]:
    """md 표와 알림이 같은 "NEW" 를 쓰게 하는 한 곳 (`build_report_md` 의 `new_top` 과 같은 식).

    Args:
        theme: 테마 id.
        picks: 그 테마의 종목 dict 목록.
        diff: `diff_digests` 의 결과.

    Returns:
        `NEW` 를 달 티커 집합. 첫 실행이면 `picks` 전부.
    """
    if diff.get("first_run"):
        return {str(p["ticker"]) for p in picks}
    return {str(x) for x in (diff.get("stocks", {}).get(theme, {}) or {}).get("new_in_top", [])}


def build_digest_alert(digest: dict[str, Any], asof_d: date, *, picks_per_theme: int = 3) -> Alert:
    """다이제스트 → `AlertKind.DAILY_DIGEST` 알림.

    담는 것: **`HONESTY_HEADER` 와 같은 고지**(파일이 두 번 적는 것을 텔레그램도 적는다 —
    본문이 종합·순위를 나열하므로 알림만 보는 사람이 그것을 선정 규칙으로 읽으면 안 된다) ·
    오늘 새로 올라온 것 · **상위 K 테마 전부**(점수·pool·플래그) · 소표본 강등 ·
    **테마별 종목**(그룹·종합·S/T/M·가격·거래대금·레드플래그) · 쓰인 플래그의 뜻 · 보유 점검 요약.
    본문 ≤ `TELEGRAM_MAX_CHARS`(4000). 넘치면 **종목 → 테마 → 새 항목** 순으로 줄이고
    **줄인 개수를 본문에 적는다** (`CLAUDE.md` §2 조용한 절단 금지). 문구 규약은
    `format_alert` 안의 `assert_wording_ok` 가 강제한다.

    Args:
        digest: `run_daily` 가 만든 다이제스트 dict.
        asof_d: 알림 기준일.
        picks_per_theme: 테마당 싣기 시작하는 종목 수. 본문이 넘치면 3 까지,
            무효화 조건을 뺀 뒤에도 넘치면 1 까지 줄인다.

    Returns:
        `text` 가 채워진 `AlertKind.DAILY_DIGEST` 알림.
    """
    news = new_item_lines(digest["diff"])
    path = f"state/daily/{digest['asof']}/digest.md"
    all_themes = digest["themes"]

    def theme_blocks(n_themes: int, n_picks: int, *, thesis: int = 2) -> list[dict[str, Any]]:
        """`thesis`: 2 = 논지 + 무효화 조건 1개 · 1 = 논지만 (길이에 밀릴 때). 논지 줄 자체는
        절대 빠지지 않는다 — 명단이 어느 논지 아래 있는지가 이 알림에서 가장 먼저 읽혀야 한다."""
        out = []
        for t in all_themes[:n_themes]:
            head = f"{t['theme']} — 점수 {_f2(t['score'])} · pool {_f2(t['pool'])}"
            if t.get("rank") is not None:
                head += f" · 스코어보드 {int(t['rank'])}위"
            if t.get("flags"):
                head += f" · {', '.join(t['flags'])}"
            all_picks = t.get("picks") or []
            new_top = _new_top_for(str(t["theme"]), all_picks, digest.get("diff") or {})
            picks = [_alert_pick_line(p, new_top) for p in all_picks[:n_picks]]
            n_elig = len(t.get("eligible_tickers") or [])
            th = t.get("thesis") or {}
            out.append(
                {
                    "head": head,
                    "picks": picks,
                    "n_eligible": n_elig,
                    # 논지 한 줄 + 무효화 조건 1개 — 길이 제한 때문에 자른다. 전문은 digest.md
                    "thesis": (
                        (
                            _clip(str(th.get("claim") or ""), 140)
                            if th.get("found")
                            else NO_THESIS_NOTE
                        )
                        if thesis >= 1
                        else ""
                    ),
                    "invalidation": (
                        _clip(str((th.get("invalidations") or [""])[0]), 110) if thesis >= 2 else ""
                    ),
                    "n_invalidations": len(th.get("invalidations") or []),
                    "n_excluded": len(t.get("excluded") or []),
                }
            )
        return out

    def legend_for(blocks: list[dict[str, Any]]) -> list[str]:
        text = " ".join(b["head"] for b in blocks)
        return [meaning for key, meaning in FLAG_MEANING if key in text]

    def make(n_themes: int, n_picks: int, kept_news: int, thesis: int = 2) -> Alert:
        blocks = theme_blocks(n_themes, n_picks, thesis=thesis)
        pc = digest.get("positions_check")
        return Alert(
            AlertKind.DAILY_DIGEST,
            asof_d,
            "-",
            None,
            {
                "asof": digest["asof"],
                "new_items": news[:kept_news],
                "omitted": len(news) - kept_news,
                "themes": blocks,
                "themes_omitted": len(all_themes) - n_themes,
                "picks_per_theme": n_picks,
                # 길이에 밀려 무효화 조건을 뺐으면 그렇다고 적는다 (CLAUDE.md §2)
                "thesis_trimmed": (
                    "" if thesis >= 2 else "길이 제한으로 무효화 조건을 뺐다 — 전문은 아래 경로에"
                ),
                "legend": legend_for(blocks),
                # 무엇을 껐는지 알림에도 적는다 — 조용히 끄지 않는다 (`CLAUDE.md` §2)
                "penalty_note": axes.disabled_penalty_note(),
                "check": pc,
                "demoted": list(digest.get("demoted") or []),
                "honesty": HONESTY_HEADER,
                "path": path,
            },
        )

    def built(n_themes: int, n_picks: int, kept_news: int, thesis: int = 2) -> Alert:
        a = make(n_themes, n_picks, kept_news, thesis)
        a.text = format_alert(a)
        return a

    n_t, n_p, kept, th = len(all_themes), picks_per_theme, len(news), 2
    a = built(n_t, n_p, kept, th)
    # 줄이는 순서: 종목(3개까지) → 무효화 조건 → 종목(1개까지) → 테마 → 새 항목.
    # **논지 한 줄은 마지막까지 남긴다** — 명단이 어느 논지 아래 있는지가 이 알림의 요점이다.
    # 무효화 조건 전문·나머지 종목·제외 사유는 `digest.md` 에 그대로 있고 알림이 그 경로를 적는다.
    # 줄인 사실은 어느 경우든 본문에 남는다 (`CLAUDE.md` §2).
    while len(a.text) > TELEGRAM_MAX_CHARS and n_p > 3:
        n_p -= 1
        a = built(n_t, n_p, kept, th)
    while len(a.text) > TELEGRAM_MAX_CHARS and th > 1:
        th -= 1
        a = built(n_t, n_p, kept, th)
    while len(a.text) > TELEGRAM_MAX_CHARS and n_p > 1:
        n_p -= 1
        a = built(n_t, n_p, kept, th)
    while len(a.text) > TELEGRAM_MAX_CHARS and n_t > 3:
        n_t -= 1
        a = built(n_t, n_p, kept, th)
    while len(a.text) > TELEGRAM_MAX_CHARS and kept > 0:
        kept -= 1
        a = built(n_t, n_p, kept, th)
    return a


# ---------------------------------------------------------------- run_daily


def unjudged_above_best(digest: dict[str, Any]) -> list[str]:
    """**편입 가능한 것보다 순위가 높은데 판별을 안 받은 테마** — 점수 높은 순.

    사용자가 원하는 것은 134개 전수 판별이 아니라 *"최고의 섹터 중 편입 가능한 것"* 이다
    (2026-08-29). 그러려면 **지금 최선의 편입 가능 테마보다 위에 있는 미판별 테마**만
    보면 된다. 그 아래는 봐도 답을 바꾸지 못한다.

    편입 가능이 하나도 없으면 미판별 전부가 후보다 — 비교할 바닥이 없기 때문이다.

    실제로 2026-08-29 에 `life_science_tools`(0.78)가 편입 가능 `shipping_container`(0.77)
    **위에** 있으면서 판별을 안 받은 상태였다. 그것이 편입 가능이면 오늘의 답이 바뀐다.

    Args:
        digest: `themes`(점수)·`judged`(판별 결과)가 있는 다이제스트.

    Returns:
        미판별 테마 id 목록 — 점수 내림차순. 점수가 없는 테마는 빠진다.
    """
    themes = digest.get("themes") or []
    judged = {str(j["theme"]): j for j in (digest.get("judged") or [])}
    scored = [
        (float(t.get("score") or 0.0), str(t["theme"]))
        for t in themes
        if t.get("score") is not None
    ]
    best = max(
        (sc for sc, th in scored if judged.get(th, {}).get("portfolio_eligible")),
        default=None,
    )
    out = [
        th
        for sc, th in sorted(scored, reverse=True)
        if th not in judged and (best is None or sc > best)
    ]
    return out


def _research_until_eligible(
    report: RunReport,
    digest: dict[str, Any],
    asof_s: str,
    *,
    enabled: bool,
    write: bool,
    scan: ScanResult | None = None,
) -> tuple[str, ...]:
    """미판별 테마를 **위에서부터** 판별하고 **편입 가능이 나오면 멈춘다**.

    왜 멈추나: 목적이 "최고의 섹터 중 편입 가능한 것" 하나이기 때문이다. 그것을 찾은 뒤의
    판별은 답을 바꾸지 못하면서 시간만 쓴다 — 한 테마가 4역할 × 웹검색이라 몇 분이다.

    구독 CLI(`--provider claude_code`)로 돈다 — **크레딧 0.** 느린 대신 공짜이고, 하루에
    한둘이면 감당된다. 실패는 다이제스트를 죽이지 않고 단계로 보고한다 (`CLAUDE.md` §2).

    Args:
        report: 단계 장부. `research` 단계 결과를 여기에 더한다.
        digest: 판별 대상을 고를 다이제스트 (`unjudged_above_best`).
        asof_s: 기준일 ISO 문자열 — L3 입력 조립의 기준.
        enabled: 거짓이면 건너뛴다 (`--no-research`).
        write: 거짓이면 판별 결과를 저장할 수 없어 건너뛴다.
        scan: 오늘 스캔. 주어지면 스냅샷으로 저장하고, L3 가 그 스냅샷을 읽는다고
            확인된 경우에만 판별한다.

    Returns:
        이번에 판별을 마친 테마 id 튜플 (판별 순서). 건너뛰었으면 빈 튜플.
    """
    t = _Timer()
    if not enabled:
        report.add(StepResult("research", "skipped", "--no-research", seconds=t.seconds))
        return ()
    # no-write 면 판별하지 않는다. 판별 결과(thesis)는 `state/theses/` 에 저장돼야 다이제스트가
    # 다시 읽어 반영한다(`all_theses`) — 저장하지 않으면 테마당 몇 분짜리 LLM 호출을 하고 결과를
    # 버린다. 실사(`audit`)가 이미 같은 이유로 `write` 에 묶여 있다.
    if not write:
        report.add(
            StepResult(
                "research",
                "skipped",
                "no-write — 판별 결과를 저장할 수 없어 부르지 않았다",
                seconds=t.seconds,
            )
        )
        return ()
    # **없는 것과 실패한 것은 다르다.** 구독 CLI 가 안 깔린 환경(CI·합성 테스트)에서
    # 판별을 시도하면 매번 "failed" 가 뜬다 — 그것은 고장이 아니라 전제 미충족이다.
    import shutil

    if shutil.which("claude") is None:
        # cron 의 PATH 는 `/usr/bin:/bin` 뿐이라 `~/.local/bin/claude` 를 못 찾는다 — 2026-08-28
        # daily.log 의 판별이 매번 이 사유로 건너뛰어졌다. 사유에 원인과 처방을 같이 적는다.
        report.add(
            StepResult(
                "research",
                "skipped",
                "`claude` CLI 가 PATH 에 없다 — 구독 경로로 판별할 수 없다 "
                "(cron 이면 `msa ops schedule --print-cron` 의 PATH 줄을 쓴다)",
                seconds=t.seconds,
            )
        )
        return ()

    todo = unjudged_above_best(digest)
    if not todo:
        report.add(
            StepResult(
                "research",
                "skipped",
                "편입 가능 테마보다 위에 있는 미판별 테마가 없다",
                seconds=t.seconds,
            )
        )
        return ()

    from msa.l3.contracts import InputsError, assemble_inputs, latest_scan_dir
    from msa.l3.pipeline import run_research
    from msa.l3.providers import make_provider

    p = paths()
    # **판별 대상을 고른 스캔을 L3 입력으로도 쓴다.** 일간 스캔은 메모리에만 있고, L3 입력
    # (`latest_scan_dir`)은 디스크의 최신 스캔을 읽는다. 저장하지 않으면 오늘 점수로 고른 테마를
    # 주간 실행이 남긴 지난 스캔의 scorecard 로 판별한다.
    snap: Path | None = None
    if scan is not None:
        try:
            snap = write_scan_snapshot(scan)
        except Exception as e:
            report.add(
                StepResult(
                    "research",
                    "failed",
                    f"오늘 스캔을 저장하지 못해 판별하지 않았다 — {_err(e)}",
                    seconds=t.seconds,
                )
            )
            return ()
        # 저장했다는 것과 L3 가 그것을 고른다는 것은 다른 사실이다 — 고르는 쪽에 물어 본다.
        # asof 이하에 더 늦은 스캔이 있으면(다른 스토어로 돈 수동 실행 등) L3 는 그것을 읽는다.
        try:
            picked: Path | None = latest_scan_dir(p.scans, asof_s)
        except InputsError:
            picked = None
        if picked is None or picked.resolve() != snap.resolve():
            other = picked.name if picked is not None else "없음"
            report.add(
                StepResult(
                    "research",
                    "failed",
                    f"L3 입력이 오늘 스캔({snap.name})이 아니라 {other} 을 읽는다 "
                    "— 판별하지 않았다",
                    [rel(snap)],
                    t.seconds,
                )
            )
            return ()
    done: list[str] = []
    found: str | None = None
    err: str | None = None
    for theme in todo:
        try:
            inputs = assemble_inputs(theme, state_dir=p.state, asof=asof_s)
            res = run_research(
                inputs,
                make_provider("claude_code", theme_id=theme),
                theses_root=p.theses,
                write=True,
            )
        except Exception as e:  # 판별 실패가 다이제스트를 죽이지 않게
            err = f"{theme}: {_err(e)}"
            break
        done.append(theme)
        if res.gate.portfolio_eligible:
            found = theme
            break

    bit = f"판별 {len(done)}/{len(todo)}"
    if snap is not None:
        bit += f" · L3 입력 스캔 {snap.name}"
    if found:
        bit += f" · **{found} 편입 가능 — 여기서 멈췄다**"
    elif done:
        bit += " · 전부 편입 불가"
    if err:
        bit += f" · 중단: {err}"
    report.add(
        StepResult(
            "research",
            "failed" if err and not done else "ok",
            bit,
            [rel(snap)] if snap is not None else [],
            t.seconds,
        )
    )
    return tuple(done)


def _audit_eligible(
    report: RunReport, digest: dict[str, Any], asof_s: str, *, enabled: bool
) -> None:
    """**편입 가능 테마의 근거만** 실사한다 (`l3.evidence_audit`).

    왜 여기서 하나: 사람이 실제로 돈을 걸 후보는 편입 가능 테마뿐이고, 그 판정을 만든
    증거가 원문에 있는지는 **매번 확인해야 하는 것**이지 한 번 해두고 잊을 것이 아니다.
    2026-08-25 실사에서 표본의 20% 가 원문에 없는 수치였다.

    편입 불가 테마는 건너뛴다 — 사지 않을 테마의 URL 수십 개를 매일 받을 이유가 없다.
    실패는 다이제스트를 죽이지 않지만 **단계로 보고한다** (`CLAUDE.md` §2).

    Args:
        report: 단계 장부. `audit` 단계 결과와 테마별 실패 사유(`notes`)를 더한다.
        digest: 다이제스트. 결과를 `evidence_audit` 키에 써 넣는다 (제자리 수정).
        asof_s: 기준일 ISO 문자열 — 이 날짜 이하의 논지를 찾아 실사한다.
        enabled: 거짓이면 건너뛴다.
    """
    t = _Timer()
    if not enabled:
        report.add(StepResult("audit", "skipped", "--no-audit", seconds=t.seconds))
        return
    ok = [j for j in (digest.get("judged") or []) if j.get("portfolio_eligible")]
    if not ok:
        report.add(StepResult("audit", "skipped", "편입 가능 테마가 없다", seconds=t.seconds))
        return

    from msa.l3.evidence_audit import audit_thesis, http_fetch
    from msa.l3.evidence_triage import run_triage
    from msa.thesis import find_thesis, read_thesis_yaml

    p = paths()
    out: dict[str, Any] = {}
    for j in ok:
        theme = str(j["theme"])
        path = find_thesis(theme, asof_s, p.theses)
        if path is None:
            out[theme] = {"error": "논지를 찾지 못했다"}
            continue
        try:
            res = audit_thesis(read_thesis_yaml(path), http_fetch)
        except Exception as e:  # 네트워크 사고가 다이제스트를 죽이지 않게
            out[theme] = {"error": f"{type(e).__name__}: {e}"}
            continue
        # **어느 것을 먼저 열지**까지 정한다 (`l3.evidence_triage`). 목록만 내면 사람이
        # 13건을 매일 손으로 훑어야 하고, 그러면 아무도 안 본다. 에이전트가 실패하면
        # 기계 순서로 내려가되 그 사실을 적는다 (`CLAUDE.md` §2).
        thesis = read_thesis_yaml(path)
        items, why = run_triage(theme, res.checks, thesis.get("evidence") or [], res.axis_refs)
        # 반박이 아니라 **미처리**(못 찾았거나 못 읽은) 증거의 id — 관문③(`sector._evidence`)
        # 가 대장이 이 특정 id 들을 덮는지 확인하는 데 쓴다. 대장에 "무언가" 있다는 사실만으로
        # 미처리 근거 전체를 지우면(2026-09 리뷰) 대장에 없는 다른 증거의 미처리 상태가
        # 조용히 통과로 바뀐다.
        unresolved_ids = [
            c.evidence_id
            for c in res.checks
            if c.status in ("partial", "unreachable", "unsupported")
        ]
        out[theme] = {
            "counts": res.counts(),
            "unverified_axes": res.unverified_axes(),
            "checked": len(res.checks),
            "unresolved_ids": unresolved_ids,
            "triage": [
                {
                    "evidence_id": x.evidence_id,
                    "verdict": x.verdict,
                    "why": x.why,
                    "look_for": x.look_for,
                    "axes": list(x.axes),
                    "url": next((c.url for c in res.checks if c.evidence_id == x.evidence_id), ""),
                }
                for x in items
            ],
            "triage_fallback": why,
        }
    digest["evidence_audit"] = out
    # 실패한 테마를 **센다.** 예전에는 모든 테마가 오류(네트워크·논지 없음)여도 "ok · 0테마
    # 근거 0건" 처럼 보였다 — 실사를 안 한 것과 실사했는데 깨끗한 것이 구별되지 않았다 (§2).
    errors = {k: str(v["error"]) for k, v in out.items() if "error" in v}
    for k, why in errors.items():
        report.notes.append(f"audit {k}: {why}")
    bad = sum(v.get("counts", {}).get("partial", 0) for v in out.values() if "counts" in v)
    n = sum(v.get("checked", 0) for v in out.values() if "checked" in v)
    first = sum(
        1 for v in out.values() for x in (v.get("triage") or []) if x["verdict"] == "open_first"
    )
    fell_back = [k for k, v in out.items() if v.get("triage_fallback")]
    note = f" · 기계 순서로 내려감 {fell_back}" if fell_back else ""
    if errors:
        note += f" · 실사 실패 {len(errors)}테마 {sorted(errors)}"
    report.add(
        StepResult(
            "audit",
            "failed" if len(errors) == len(out) else "ok",
            f"{len(out)}테마 · 근거 {n}건 · 못 찾은 숫자 {bad}건 · **먼저 열 것 {first}건**{note}",
            seconds=t.seconds,
            details={"failed": errors},
        )
    )


#: `triage.csv` 의 앞 열 — 점수와 그 성분. 뒤에는 참고 열이 붙는다.
TRIAGE_LEAD_COLUMNS = (
    "partition",
    "triage",
    "ticker",
    "theme",
    "j",
    "c",
    "r",
    "from_52w_high",
)

#: **참고 열 — 점수 입력이 아니다.** 사람이 읽으라고 싣는다 (스펙 §5.2·§5.3).
#: `s_pct`·`composite`·`rs_rating` 이 여기 있는 것은 의도다: 실리되 점수에는 안 들어간다.
TRIAGE_REFERENCE_COLUMNS = (
    "price",
    "adv20_usd",
    "red_flags",
    "survival_unjudged",
    "s_pct",
    "t_pct",
    "m_pct",
    "composite",
    "rs_rating",
    "from_52w_low",
)


def _regime_block(digest: dict[str, Any]) -> dict[str, Any]:
    """기준일의 주 이하에서 가장 최근 주간 레짐을 읽어 테마별 R 계수로 편다 (P2, `docs/25`).

    레짐이 없으면 `tilts` 가 비고 계수는 1.0 이 된다 — **없는 것을 중립이라 말하지 않는다.**
    `note` 가 어느 쪽인지 적는다. 기준일 뒤 주의 레짐은 읽지 않고(look-ahead, #38), 고른
    레짐이 몇 주 전 것인지와 `REGIME_STALE_WEEKS` 를 넘었는지를 `note` 에 적는다.
    낡은 레짐도 계수는 그대로 곱한다 — 경고만 단다. 디스크에 남은 합성(`--dry-run`)
    레짐은 고르지 않고 건너뛴 파일을 `synthetic_skipped`·`note` 에 싣는다 (#39).

    Args:
        digest: `asof`(기준일 ISO 날짜)·`themes`·(있으면) `balance.surveyed` 가 있는
            다이제스트. 테마는 계수를 만들 모집단이다. `asof` 가 없으면 주로 거르지 않고
            나이를 재지 않는다고 `note` 에 적는다.

    Returns:
        `week`·`age_weeks`·`stale`·`synthetic_skipped`·`note`·`declared`·`tilts`(계수가
        1.0 이 아닌 테마 → R 계수) 키의 dict.
    """
    from msa.l2 import analyst as regime_analyst
    from msa.l2 import regime as regime_mod
    from msa.themes import load_themes

    # 읽다 실패하면 **여기서 삼키지 않는다** — `_guarded_block` 이 받아 `regime` 을 실패로
    # 적어야 관문⑤ 가 "계수 없음 — 막지 않는다" 로 전 테마를 통과시키지 않는다 (`CLAUDE.md` §2).
    asof_raw = digest.get("asof")
    asof = date.fromisoformat(str(asof_raw)) if asof_raw else None
    got = regime_mod.pick(paths().regime, asof)
    doc = got.doc
    # 레짐이 아예 없으면 펼 계수도 없다 — 그것은 실패가 아니라 "아직 안 돌렸다" 이다
    classes = regime_analyst.theme_classes(load_themes()) if doc else {}
    # **관문⑤(`sector._macro`)가 평가하는 모집단과 같아야 한다** — `sector.evaluate` 는
    # 상위 K 밖이라도 수급 조사(L3.5)를 돌린 테마를 체인에 끌어들인다(§우주). 여기서
    # top-K 만 계수를 만들면 그 바깥 테마는 "레짐 계수 없음 — 막지 않는다" 로 읽히는데,
    # 실제로는 계수가 있을 수 있다 (2026-09 리뷰).
    themes_now = {str(e.get("theme")) for e in (digest.get("themes") or [])}
    themes_now |= {str(t) for t in (digest.get("balance") or {}).get("surveyed") or []}
    tilts = regime_mod.tilts_by_theme(doc, {t: classes[t] for t in themes_now if t in classes})
    return {
        "week": got.week if doc else None,
        "age_weeks": got.age_weeks if doc else None,
        "stale": got.stale if doc else False,
        "synthetic_skipped": list(got.synthetic),
        "note": _regime_note(regime_analyst.summarize(doc), got, asof, have_doc=bool(doc)),
        "declared": regime_mod.declared_constants(),
        # **1.0 인 것은 싣지 않는다** — 계수가 붙은 테마만 남겨야 무엇이 실제로 밀렸는지 보인다
        "tilts": {k: v for k, v in tilts.items() if v != 1.0},
    }


def _regime_note(summary: str, got: Pick, asof: date | None, *, have_doc: bool) -> str:
    """레짐 요약 한 줄에 **나이·낡음·건너뛴 파일**을 붙인다 — 숨기지 않는다 (#38·#39).

    Args:
        summary: `analyst.summarize` 의 한 줄.
        got: `regime.pick` 의 결과.
        asof: 기준일. None 이면 나이를 재지 않았다고 적는다.
        have_doc: 고른 문서가 있는가.

    Returns:
        다이제스트 `regime.note` 문장.
    """
    from msa.l2.regime import REGIME_STALE_WEEKS

    parts = [summary]
    if have_doc:
        if asof is None:
            parts.append("기준일을 몰라 레짐의 나이를 재지 않았다")
        else:
            parts.append(f"기준일 {asof.isoformat()} 기준 {got.age_weeks}주 전 판정")
        if got.stale:
            parts.append(
                f"**낡음 — 선언 상한 REGIME_STALE_WEEKS={REGIME_STALE_WEEKS}주를 넘었다. "
                "계수는 그대로 곱했다. `msa regime` 으로 이번 주 판정을 돌린다**"
            )
    if got.after_asof:
        parts.append(f"기준일 뒤 주의 레짐 {got.after_asof}개는 읽지 않았다 (look-ahead 방지)")
    if got.skipped:
        parts.append(
            f"파일명이 ISO 주(YYYY-Www)가 아니라 건너뛴 파일 {len(got.skipped)}개: "
            + ", ".join(got.skipped)
        )
    if got.synthetic:
        # 합성 레짐을 건너뛰지 않았다면 이 파일이 골라졌다 — 왜 그 주가 아닌지를 적는다 (#39)
        parts.append(
            f"**합성(--dry-run) 레짐 {len(got.synthetic)}개는 판정으로 읽지 않았다**: "
            + ", ".join(got.synthetic)
            + " — 지우거나 `msa regime` 으로 그 주를 다시 돌린다"
        )
    return " · ".join(parts)


def regime_warning_md(digest: dict[str, Any]) -> list[str]:
    """레짐이 낡았거나 합성 레짐을 건너뛰었으면 다이제스트 머리에 경고 한 줄을 단다
    (#38·#39).

    Args:
        digest: (있으면) `regime` 블록(`_regime_block` 산출)이 붙은 다이제스트.

    Returns:
        경고 인용 줄과 빈 줄. 레짐 블록이 없거나, 낡지 않았고 건너뛴 합성 레짐도 없으면
        빈 목록.
    """
    block = digest.get("regime") or {}
    if not (block.get("stale") or block.get("synthetic_skipped")):
        return []
    return [f"> {block.get('note')}", ""]


def _stock_notes_block(digest: dict[str, Any]) -> dict[str, float]:
    """티커 → `J_ticker` 성분 (P3, 설계 §9.2).

    **노트가 없는 종목은 키가 없다** — 그러면 `J = J_theme` 이 되어 오늘의 식이 그대로
    특수해가 된다. 없음을 0 으로 채우면 분석가를 안 부른 종목이 "재무가 무너지는 종목" 과
    같은 값을 받는다 (`CLAUDE.md` §2).

    합성(`--dry-run`) 노트는 J 에 넣지 않고, 건너뛴 티커를 `digest["stock_notes_synthetic"]`
    에 적는다 — 로그만으로는 리포트를 읽는 사람이 모른다 (#39, `CLAUDE.md` §2).

    Args:
        digest: `themes[*].picks` 가 있는 다이제스트 — 노트를 찾을 티커 모집단.
            `stock_notes_synthetic` 키를 여기서 쓴다.

    Returns:
        티커 → `J_ticker` 성분. 노트가 없는 티커는 키가 없고, 노트 디렉터리를
        읽지 못하면 빈 dict.
    """
    from msa.l4 import analyst as stock_analyst

    tickers = [
        str(p.get("ticker")) for e in (digest.get("themes") or []) for p in (e.get("picks") or [])
    ]
    root = paths().stock_notes
    # 티커마다 따로 읽는다 — 깨진 노트 하나가 다른 종목의 `breaking` 판정까지 지우면 안 된다.
    got: dict[str, float] = {}
    skipped: list[str] = []
    unreadable: list[str] = []
    for t in dict.fromkeys(tickers):
        try:
            got |= stock_analyst.load_all(root, [t])
            skipped += stock_analyst.skipped_synthetic(root, [t])
        except Exception as e:
            log.warning("종목 노트 %s 를 읽지 못했다 — J 는 테마 성분만으로 간다: %s", t, _err(e))
            unreadable.append(t)
    digest["stock_notes_unreadable"] = sorted(unreadable)
    if skipped:
        # **조용히 버리지 않는다** (`CLAUDE.md` §2). --dry-run 산출이 스토어에 남아 있다는
        # 사실을 사람이 알아야 지울지 다시 돌릴지 정한다.
        log.warning("합성 노트 %d건은 점수에서 제외했다: %s", len(skipped), " ".join(skipped))
    digest["stock_notes_synthetic"] = skipped
    return got


def _scan_pools(sb: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """테마 → 스코어보드의 `pool`·`score`. 상위 K 밖 테마의 ① 관문을 채우는 데 쓴다.

    Args:
        sb: L1 스코어보드 표 (`theme` 이 인덱스 이름이거나 열).

    Returns:
        테마 → {`pool`, `score`} (결측은 None). 표가 비었거나 `theme` 이 없으면 빈 dict.
    """
    out: dict[str, dict[str, Any]] = {}
    if sb is None or len(sb) == 0:
        return out
    # `theme` 은 열이 아니라 **인덱스 이름**이다 (`msa.l1.scoreboard` 가 그렇게 만든다).
    # 열로 찾으면 항상 빈 dict 가 나오고 상위 K 밖 테마의 ① 관문이 통째로 비어버린다.
    frame = sb.reset_index() if sb.index.name == "theme" else sb
    if "theme" not in frame.columns:
        return out
    for _, row in frame.iterrows():
        out[str(row["theme"])] = {"pool": _num(row.get("pool")), "score": _num(row.get("score"))}
    return out


def _sector_block(digest: dict[str, Any]) -> dict[str, Any]:
    """관문 체인 (`msa.sector`) — **모든 계층을 하나로 꿴다.**

    새 계산은 없다. 여섯 계층이 이미 낸 판정을 읽어 "어디서 막혔나" 만 정한다.

    Args:
        digest: 앞 단계 블록이 모두 붙은 다이제스트 (`msa.sector.evaluate` 입력).

    Returns:
        `declared`·`headline`·`cleared`·`rows`(테마별 관문 결과) 키의 dict.
    """
    from msa import sector as sector_mod

    rows = sector_mod.evaluate(digest)
    return {
        "declared": sector_mod.declared_constants(),
        "headline": sector_mod.headline(rows),
        "cleared": [r.theme for r in sector_mod.cleared(rows)],
        "rows": [
            {
                "theme": r.theme,
                "cleared": r.cleared,
                "blocked_at": r.blocked_at,
                "depth": r.depth,
                "gates": [{"key": g.key, "passed": g.passed, "why": g.why} for g in r.gates],
            }
            for r in rows
        ],
    }


def _balance_block(digest: dict[str, Any]) -> dict[str, Any]:
    """편입 가능 테마의 수급 조사 요약 (L3.5, `docs/26` §3.5).

    **점수에 안 들어간다.** 읽기만 하고 트리아지에 전달하지 않는다 — 수급이 타이트한 것과
    지금 살 자리인 것은 다른 명제다. 조사가 **없는** 편입 가능 테마를 짚는 것이 이 블록의
    절반이다: 없는 것을 "중립" 으로 읽지 않는다 (`CLAUDE.md` §2). 합성(`--dry-run`)
    조사는 판정으로 읽지 않고 `synthetic` 에 세어 싣는다 (#39).

    Args:
        digest: `judged` 가 있는 다이제스트 — 편입 가능 테마를 읽는다.

    Returns:
        `surveyed`(조사가 있는 테마)·`missing`(편입 가능인데 조사 없음)·
        `lines`(요약 줄)·`verdicts`(테마 → 수급 판정)·`unreadable`(읽지 못한 조사 →
        사유)·`synthetic`(합성 문서뿐이라 건너뛴 테마) 키의 dict.
    """
    from datetime import date as _date

    from msa.l35 import balance as balance_mod

    eligible = {
        str(j["theme"]) for j in (digest.get("judged") or []) if j.get("portfolio_eligible")
    }
    root = paths().balance
    # 과거 기준일로 다시 돌릴 때 그 뒤에 만든 조사를 읽으면 look-ahead 다 (레짐 블록과 같은 규칙)
    today = _date.fromisoformat(str(digest["asof"])) if digest.get("asof") else _date.today()
    after_asof: list[str] = []

    # **가진 조사는 전부 싣는다** — 편입 가능 여부와 무관하게. 수급 조사는 그 테마가 오늘
    # 후보인가와 독립인 연구 문서이고, 편입 가능한 것만 싣던 초안은 2026-08-29 에 실제로
    # `silver_miners` 조사를 리포트에서 통째로 지웠다. 조사해 둔 것이 안 보이면 아무도
    # 다시 안 본다.
    have: list[str] = []
    try:
        if root.exists():
            have = sorted(f.name.removesuffix(".balance.yaml") for f in root.glob("*.balance.yaml"))
    except Exception:
        log.warning("수급 조사를 읽지 못했다", exc_info=True)

    lines: list[str] = []
    surveyed: list[str] = []
    # 관문 체인(`msa.sector`)이 읽는 판정 지도. 요약 문장에서 다시 파싱하지 않게 따로 싣는다.
    verdicts: dict[str, str] = {}
    # 읽지 못한 조사 — **세어서 싣는다** (`CLAUDE.md` §2). 예전에는 조용히 건너뛰었고,
    # 판정 지도를 만드는 두 번째 루프가 같은 파일을 가드 없이 다시 읽어 그 사이 파일이
    # 깨지면 실행 전체가 죽었다 (#34). 이제 한 번만 읽고 그 문서를 두 용도에 쓴다.
    unreadable: dict[str, str] = {}
    # 합성 조사 — `--dry-run` 이 #48 전에 실제 조사 자리에 남긴 것. 관문 ④ 지도와 요약 줄에
    # 넣으면 MockProvider 의 판정이 조사 결과로 읽힌다. **빼고, 센다** (#39, `CLAUDE.md` §2).
    synthetic: list[str] = []
    for theme in have:
        try:
            doc = balance_mod.read(root, theme)
        except Exception as e:
            log.warning("수급 조사 %s 를 읽지 못했다 — %s", theme, _err(e))
            unreadable[theme] = _err(e)
            continue
        if doc is None:
            continue
        if balance_mod.is_synthetic(doc):
            synthetic.append(theme)
            continue
        done = balance_mod.survey_date(doc)
        if done is not None and done > today:
            after_asof.append(theme)
            continue
        surveyed.append(theme)
        mark = "" if theme in eligible else " *(오늘 편입 가능 테마는 아니다)*"
        lines.append(balance_mod.summarize_theme(doc, today=today) + mark)
        v = (doc.get("balance") or {}).get("verdict")
        if v:
            verdicts[theme] = str(v)

    # 편입 가능인데 조사가 없는 것 — 이 목록이 다음에 `msa balance` 를 돌릴 대상이다.
    # 읽지 못한 조사는 "없음" 이 아니다 — `unreadable` 에 따로 있다. 합성 조사뿐인 테마도
    # `synthetic` 에 따로 있다 — 두 번 세지 않는다.
    missing = sorted(eligible - set(surveyed) - set(unreadable) - set(synthetic))
    if after_asof:
        log.warning("기준일 %s 뒤의 수급 조사 %d건은 뺐다: %s", today, len(after_asof), after_asof)
    if synthetic:
        log.warning("합성 수급 조사 %d건은 판정에서 뺐다: %s", len(synthetic), " ".join(synthetic))
    return {
        "surveyed": surveyed,
        "missing": missing,
        "lines": lines,
        "verdicts": verdicts,
        "unreadable": unreadable,
        "synthetic": synthetic,
    }


def _risk_block(digest: dict[str, Any]) -> dict[str, Any]:
    """구획 I-A·I-B 에 대한 집중 경고와 PM 슬롯 (P4, 설계 §9.3).

    **점수는 손대지 않는다** — `triage.rows` 를 읽기만 하고 되쓰지 않는다.

    Args:
        digest: `triage.rows` 가 있는 다이제스트.

    Returns:
        `note`·`declared`·`partitions`(구획 I-A·I-B → `risk.review` 결과) 키의 dict.
        상관 군집을 읽지 못하면 `partitions` 가 비고 `note` 가 사유를 적는다.
    """
    from msa.l4 import risk as risk_mod
    from msa.themes import load_themes

    rows = (digest.get("triage") or {}).get("rows") or []
    try:
        clusters = risk_mod.theme_clusters(load_themes())
    except Exception as e:
        return {
            "note": f"상관 군집을 읽지 못했다 ({type(e).__name__}: {e}) — 집중 경고 없음",
            "declared": risk_mod.declared_constants(),
            "partitions": {},
        }
    return {
        "note": "경고는 점수를 깎지 않는다 — 겹친다고 말할 뿐이다",
        "declared": risk_mod.declared_constants(),
        "partitions": {
            part: risk_mod.review(rows, clusters, partition=part)
            for part in (triage_mod.PARTITION_IA, triage_mod.PARTITION_IB)
        },
    }


def build_triage_block(
    digest: dict[str, Any], *, resolutions_root: Path | None = None
) -> dict[str, Any]:
    """digest 에 붙일 `triage` 블록. **새 계산은 `msa.triage` 안에만 있다.**

    `resolutions_root` 가 주어지면 증거 처리 대장을 읽어 J 에 반영한다 (P1b). 대장이
    비어 있으면 아무것도 안 바뀐다 — 사람이 아직 아무 문서도 안 열었다는 뜻이다.

    Args:
        digest: `judged` 등 앞 단계 블록이 붙은 다이제스트 (`triage.score_digest` 입력).
        resolutions_root: 증거 처리 대장 루트. None 이면 대장을 읽지 않는다.

    Returns:
        `declared`·`claim_note`·`resolutions`·`rows` 키의 dict. `resolutions` 는
        테마별 대장 요약이고, 대장을 읽지 않았으면 None.
    """
    from msa.ops import resolutions as res_mod

    ledger: dict[str, list[Any]] = {}
    if resolutions_root is not None:
        for j in digest.get("judged") or []:
            # **`effective` 다.** `load` 는 이력 전문이라 승계된 옛 판정이 섞여 있고,
            # 그것을 점수에 넣으면 뒤집힌 판정이 두 번 세어진다.
            entries = res_mod.effective(resolutions_root, str(j["theme"]))
            if entries:
                ledger[str(j["theme"])] = entries
    rows = triage_mod.score_digest(digest, ledger)
    return {
        "declared": triage_mod.declared_constants(),
        "claim_note": triage_mod.CLAIM_NOTE,
        # 대장을 **읽었다는 사실**을 산출물에 남긴다. 비어 있어도 칸은 있다 —
        # "안 읽었다" 와 "읽었는데 0건" 은 다른 말이다 (`CLAUDE.md` §2).
        "resolutions": (
            {k: res_mod.summary(v) for k, v in sorted(ledger.items())}
            if resolutions_root is not None
            else None
        ),
        "rows": [asdict(r) for r in rows],
    }


def render_triage_csv(
    rows: list[dict[str, Any]], picks_by_ticker: dict[str, dict[str, Any]]
) -> str:
    """구획·점수 + 참고 열.

    참고 열이 뒤에 오는 것은 표시가 아니라 **사실의 반영**이다 — 점수는 앞 열만으로
    만들어진다. 계산 불가는 빈 칸이다: 0 으로 쓰면 "가장 낮은 점수" 로 오해된다.

    Args:
        rows: 트리아지 행 dict 목록 (`build_triage_block` 의 `rows`).
        picks_by_ticker: 티커 → 종목 dict — 행에 없는 참고 열을 여기서 채운다.

    Returns:
        헤더 포함 CSV 문자열 (줄바꿈으로 끝난다). 값 안의 쉼표는 공백으로 바꾼다.
    """
    header = [*TRIAGE_LEAD_COLUMNS, *TRIAGE_REFERENCE_COLUMNS]
    out = [",".join(header)]
    for r in rows:
        src = picks_by_ticker.get(str(r.get("ticker")), {})
        cells: list[str] = []
        for col in header:
            value = r.get(col, src.get(col)) if col in r else src.get(col)
            if value is None:
                cells.append("")
            elif isinstance(value, bool):
                cells.append(str(value))
            elif isinstance(value, float):
                cells.append(f"{value:.6g}")
            else:
                cells.append(str(value).replace(",", " "))
        out.append(",".join(cells))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- 블록 격리 (#34)


def _guarded_block[T](
    report: RunReport,
    failed: dict[str, str],
    name: str,
    build: Callable[[], T],
    empty: Callable[[str], T],
    *,
    needs: Sequence[str] = (),
    uses: Sequence[str] = (),
    step: bool = True,
) -> T:
    """트리아지 뒤 블록 하나를 격리해 돌린다 — 실패는 **표시된 빈 값**과 단계 행으로 남는다.

    앞 단계(scan·picks·check …)와 같은 규약이다: 예외를 삼키되 `StepResult(name, "failed",
    사유)` 로 세고, 다이제스트에는 사유를 든 빈 값을 둔다. 조용한 빈 값은 "할 게 없었다" 와
    구분되지 않는다 (`CLAUDE.md` §2). 성공한 블록은 단계 행을 따로 만들지 않는다 — 그 결과는
    다이제스트에 있고 `triage` 단계가 사슬 전체를 대표한다.

    Args:
        report: 단계 장부. 실패·건너뜀 행과 비고를 여기에 더한다.
        failed: 블록 이름 → 실패 사유. 실패하거나 건너뛴 블록을 여기에 적는다 —
            뒤 블록의 `needs`·`uses` 가 이것을 본다.
        name: 블록 이름 (다이제스트 키이자 단계 이름).
        build: 블록 값을 만드는 함수.
        empty: 실패 사유 → 표시된 빈 값.
        needs: 반드시 있어야 하는 앞 블록. 하나라도 실패했으면 돌리지 않고 `skipped` 로 적는다.
        uses: 없어도 도는 앞 블록. 실패했으면 돌리되 블록의 `inputs_failed` 와 비고에 적는다.
        step: 거짓이면 단계 행을 더하지 않는다 (호출자가 같은 이름의 단계를 따로 더할 때).

    Returns:
        블록 값. 실패했거나 건너뛰었으면 `empty(사유)`.
    """
    t = _Timer()
    missing = [n for n in needs if n in failed]
    if missing:
        why = "입력 블록 실패 — " + ", ".join(missing) + " — 건너뛰었다"
        failed[name] = why
        if step:
            report.add(StepResult(name, "skipped", why, seconds=t.seconds))
        return empty(why)
    try:
        value = build()
    except Exception as e:
        log.warning("run daily: %s 블록 실패 — %s", name, _err(e))
        failed[name] = _err(e)
        if step:
            report.add(StepResult(name, "failed", _err(e), seconds=t.seconds))
        return empty(_err(e))
    soft = {n: failed[n] for n in uses if n in failed}
    if soft:
        report.notes.append(f"{name}: 입력 블록 실패 — {', '.join(soft)} — 그 입력 없이 계산했다")
        if isinstance(value, dict):
            value["inputs_failed"] = soft
    return value


def _failed_balance(why: str) -> dict[str, Any]:
    """수급 블록이 실패했을 때의 표시된 빈 값 (`_balance_block` 과 같은 키 + `failed`).

    Args:
        why: 실패 사유.

    Returns:
        빈 수급 블록.
    """
    return {
        "surveyed": [],
        "missing": [],
        "lines": [],
        "verdicts": {},
        "unreadable": {},
        "synthetic": [],
        "failed": why,
    }


def _failed_regime(why: str) -> dict[str, Any]:
    """레짐 블록이 실패했을 때의 표시된 빈 값 — 계수는 전부 1.0 이라고 적는다.

    Args:
        why: 실패 사유.

    Returns:
        빈 레짐 블록 (`_regime_block` 과 같은 키 + `failed`).
    """
    return {
        "week": None,
        "note": f"매크로 레짐 블록 실패 ({why}) — R 계수 전부 1.0",
        "declared": {},
        "tilts": {},
        "failed": why,
    }


def _failed_triage(why: str) -> dict[str, Any]:
    """트리아지 블록이 실패했을 때의 표시된 빈 값.

    Args:
        why: 실패 사유.

    Returns:
        빈 트리아지 블록 (`build_triage_block` 과 같은 키 + `failed`).
    """
    return {
        "declared": {},
        "claim_note": triage_mod.CLAIM_NOTE,
        "resolutions": None,
        "rows": [],
        "failed": why,
    }


def _failed_risk(why: str) -> dict[str, Any]:
    """리스크 블록이 실패했거나 건너뛰었을 때의 표시된 빈 값.

    Args:
        why: 실패 사유.

    Returns:
        빈 리스크 블록 (`_risk_block` 과 같은 키 + `failed`).
    """
    return {
        "note": f"리스크 블록을 만들지 못했다 ({why}) — 집중 경고 없음",
        "declared": {},
        "partitions": {},
        "failed": why,
    }


def _failed_sector(why: str) -> dict[str, Any]:
    """관문 체인이 실패했거나 건너뛰었을 때의 표시된 빈 값.

    `headline` 에 사유를 싣는다 — README 결론이 이 줄을 끌어올리므로, "통과 0개" 가 아니라
    "체인을 만들지 못했다" 가 보여야 한다.

    Args:
        why: 실패 사유.

    Returns:
        빈 관문 블록 (`_sector_block` 과 같은 키 + `failed`).
    """
    return {
        "declared": {},
        "headline": f"**관문 체인을 만들지 못했다** — {why}",
        "cleared": [],
        "rows": [],
        "failed": why,
    }


def _triage_step_reason(
    digest: dict[str, Any], failed: dict[str, str], n_ia: int
) -> tuple[str, str]:
    """`triage` 단계의 상태와 사유.

    Args:
        digest: `triage` 블록이 붙은 다이제스트.
        failed: 블록 이름 → 실패 사유 (`failed_blocks`).
        n_ia: 구획 I-A 종목 수.

    Returns:
        (상태, 사유). 트리아지나 `triage.csv` 가 실패했으면 `failed`.
    """
    if "triage" in failed:
        return "failed", f"트리아지 실패 — {failed['triage']}"
    if "triage_csv" in failed:
        return (
            "failed",
            f"구획 I-A {n_ia}종목 · triage.csv 를 만들지 못했다 — {failed['triage_csv']}",
        )
    reason = f"구획 I-A {n_ia}종목"
    soft = (digest.get("triage") or {}).get("inputs_failed") or {}
    if soft:
        reason += f" · 입력 블록 실패 — {', '.join(soft)} (그 입력 없이 계산했다)"
    return "ok", reason


#: "오늘의 결론" 블록(`<!-- MSA:LATEST -->`)이 있는 문서.
#: decaa58(2026-11-24)의 README 재구성이 블록을 `docs/guide.md` 로 옮겼는데
#: 여기는 `README.md` 를 가리켜, 그 뒤 매일 이 단계가 `skipped` 였다 (AUDIT_MASTER H3).
#: 마커가 이 파일에 있는지는 `test_audit_high.py` 가 지킨다.
LATEST_BLOCK_PATH = REPO_ROOT / "docs" / "guide.md"


def _update_readme(report: RunReport, digest: dict[str, Any], *, readme: Path | None) -> None:
    """README 의 "오늘의 결론" 블록을 다시 쓴다 (2026-08-25 사용자 지시).

    저장소를 열었을 때 가장 먼저 보이는 곳에 오늘 상태가 있어야 한다 — `state/` 를 뒤져야
    알 수 있으면 아무도 안 본다. **실패는 다이제스트를 죽이지 않는다.** 다만 조용히 넘기지도
    않는다: 단계 결과에 사유가 남는다 (`CLAUDE.md` §2). 커밋은 하지 않는다 — 사람이 한다.

    Args:
        report: 단계 장부. `readme` 단계 결과를 여기에 더한다.
        digest: 블록을 렌더링할 다이제스트.
        readme: 고칠 문서 경로. None 이면 `LATEST_BLOCK_PATH`(`docs/guide.md`).
    """
    from msa.ops.readme_block import MarkerMissing, OlderBlock, render_block, update_readme

    # 기본값이 저장소 README 다 — 그래서 **테스트는 반드시 `readme=` 를 넘겨야 한다.**
    # 안 넘기면 pytest 가 공개 문서를 합성 데이터로 덮는다 (2026-08-25 실제 발생:
    # 스토어가 도달한 적 없는 날짜와 "판별 0개" 라는 거짓이 main 에 커밋됐다).
    path = readme or LATEST_BLOCK_PATH
    t = _Timer()
    try:
        changed = update_readme(path, render_block(digest))
    except (MarkerMissing, OlderBlock) as e:
        report.add(StepResult("readme", "skipped", str(e), seconds=t.seconds))
    except OSError as e:
        report.add(StepResult("readme", "failed", f"README 갱신 실패 — {e}", seconds=t.seconds))
    else:
        msg = "블록을 다시 썼다" if changed else "내용이 같아 쓰지 않았다"
        report.add(StepResult("readme", "ok", msg, [rel(path)] if changed else [], t.seconds))


def run_daily(
    *,
    asof: str | date | None = None,
    top_k: int = 8,
    extra_themes: Sequence[str] = (),
    picks_per_theme: int = 5,
    write: bool = True,
    send: bool = False,
    audit: bool = True,
    research: bool = True,
    update_readme: bool = True,
    readme: Path | None = None,
) -> DailyResult:
    """일간 후보 다이제스트 한 번 (모듈 머리말 참조). 스캔 실패만 exit 1 — 나머지는 격리·보고.

    Args:
        asof: 기준일 (ISO 문자열 또는 `date`). None 이면 오늘(로컬 날짜).
        top_k: 스코어보드 상위 K 테마 수 (0 이상).
        extra_themes: 순위와 무관하게 넣을 지정 테마. 편입 가능 테마는 따로 더해진다.
        picks_per_theme: diff 의 "상위 N 신규" 가 보는 종목 수 (1 이상).
            명단 자체를 자르지는 않는다.
        write: 거짓이면 `state/` 에 아무것도 쓰지 않는다. 판별·실사·README 갱신·
            다이제스트 발신도 건너뛴다.
        send: 참이면 보유 점검 알림을 내보내고, `write` 도 참이면 다이제스트 요약을
            텔레그램으로 보낸다.
        audit: 편입 가능 테마의 근거 실사를 돌릴지.
        research: 미판별 테마의 L3 판별을 돌릴지.
        update_readme: "오늘의 결론" 블록을 다시 쓸지.
        readme: 블록을 쓸 문서 경로. None 이면 `LATEST_BLOCK_PATH`.
            테스트는 반드시 넘긴다.

    Returns:
        단계 장부·다이제스트·산출 경로를 담은 `DailyResult`. 스캔이 실패하면 장부만 채운다.

    Raises:
        RunError: `top_k` 가 음수이거나 `picks_per_theme` 가 1 미만일 때.
        Exception: 격리하지 않은 곳에서 난 예상 밖 예외는 그대로 올린다 — 그 전에 장부를
            `stopped` 로 표시하고 단계 표를 쓴다.
    """
    if top_k < 0:
        raise RunError(f"top_k 는 0 이상: {top_k}")
    if picks_per_theme < 1:
        raise RunError(f"picks_per_theme 는 1 이상: {picks_per_theme}")
    asof_s = _asof_str(asof)
    p = paths()
    report = RunReport(
        cadence="daily",
        asof=asof_s,
        started_at=datetime.now().isoformat(timespec="seconds"),
        write=write,
        state_root=str(p.state),
        params={
            "top_k": top_k,
            "extra_themes": [str(t) for t in extra_themes],
            "picks_per_theme": picks_per_theme,
            "send": send,
            "audit": audit,
            "update_readme": update_readme,
        },
    )
    result = DailyResult(report=report)
    # 단계 표는 **어떻게 끝나든** 남긴다 (#34). 가드 밖에서 예상 못 한 예외가 나도
    # 그날 무엇이 돌았고 어디서 멈췄는지를 기계가 읽을 수 있어야 한다. 예외는 삼키지 않는다.
    try:
        _daily_steps(
            report,
            result,
            p=p,
            top_k=top_k,
            extra_themes=extra_themes,
            picks_per_theme=picks_per_theme,
            write=write,
            send=send,
            audit=audit,
            research=research,
            update_readme=update_readme,
            readme=readme,
        )
    except BaseException as e:  # Ctrl-C 도 — 끊긴 실행을 성공으로 적지 않는다. 다시 던진다
        log.exception("run daily: 예상 밖 예외 — 중단")
        report.stopped = True
        report.stopped_reason = f"예상 밖 예외 — {_err(e)}"
        _skip_rest(report, DAILY_STEPS, f"예상 밖 예외로 중단 — {_err(e)}")
        raise
    finally:
        _write_daily_run(report, write=write)
    return result


def _daily_steps(
    report: RunReport,
    result: DailyResult,
    *,
    p: Paths,
    top_k: int,
    extra_themes: Sequence[str],
    picks_per_theme: int,
    write: bool,
    send: bool,
    audit: bool,
    research: bool,
    update_readme: bool,
    readme: Path | None,
) -> None:
    """`run_daily` 의 단계 본체. 단계 장부(`report`)와 결과(`result`)를 채운다.

    단계 표를 쓰는 일은 호출자(`run_daily`)의 `finally` 가 한다 — 여기서 어떤 예외가
    나도 표는 남는다.

    Args:
        report: 단계 장부. `asof` 가 기준일이다.
        result: 채울 실행 결과.
        p: 경로 묶음 (`paths()`).
        top_k: 스코어보드 상위 K 테마 수.
        extra_themes: 순위와 무관하게 넣을 지정 테마.
        picks_per_theme: diff 의 "상위 N 신규" 가 보는 종목 수.
        write: 거짓이면 `state/` 에 아무것도 쓰지 않는다.
        send: 텔레그램 발신 여부.
        audit: 근거 실사를 돌릴지.
        research: 미판별 테마의 L3 판별을 돌릴지.
        update_readme: "오늘의 결론" 블록을 다시 쓸지.
        readme: 블록을 쓸 문서 경로. None 이면 `LATEST_BLOCK_PATH`.
    """
    asof_s = report.asof

    # 1) scan — 경성. 실패면 중단 (부분 데이터로 후보를 내지 않는다, CLAUDE.md §2)
    t = _Timer()
    try:
        scan = run_scan(asof=asof_s, write=False)
    except Exception as e:
        log.exception("run daily: scan 실패 — 중단")
        report.add(StepResult("scan", "failed", _err(e), seconds=t.seconds))
        report.stopped = True
        report.stopped_reason = f"scan 실패 — {_err(e)}"
        _skip_rest(report, DAILY_STEPS, "scan 실패로 중단")
        return  # 중단도 기록한다(`run_daily` 의 finally) — 다이제스트는 쓰지 않는다
    result.scan = scan
    sb = scan.scoreboard.table
    report.add(scan_step_result(scan, t.seconds))

    # 2) select — 월간과 같은 규칙 (자격 상위 K + 지정; 풀 미달로 채우지 않는다)
    t = _Timer()
    # **편입 가능 테마는 순위와 무관하게 넣는다** (2026-08-26).
    # 상위 K 만 명단을 뽑으면, 판별을 통과했는데 오늘 순위가 밖인 테마의 종목이 통째로
    # 사라진다. 실제로 `managed_care`(편입 가능 0.75)가 9위라 빠졌고, 그 안에 고점 대비
    # −45%·−24%·−18% 인 종목 셋이 있었는데 결론은 "지금 들어갈 자리는 없다" 였다.
    # 사람이 돈을 걸 후보는 편입 가능 테마이지 순위 상위가 아니다.
    eligible_now = sorted({h.theme for h in all_theses(asof_s) if h.eligible} - set(extra_themes))
    sel = select_themes(sb, top_k=top_k, extra_themes=[*extra_themes, *eligible_now])
    result.selection = sel
    for n in sel.notes:
        report.notes.append(f"select: {n}")
    report.add(
        StepResult(
            "select",
            "ok",
            f"선정 {len(sel.selected)} (자격 {sel.n_eligible}/{sel.n_total}, "
            f"지정 {len(sel.extra)}"
            + (f", 소표본 강등 {len(sel.demoted)}" if sel.demoted else "")
            + ")",
            seconds=t.seconds,
        )
    )

    # 3) picks — 테마별 격리. 다이제스트용이라 스냅샷은 쓰지 않는다 (write=False)
    t = _Timer()
    errors: dict[str, str] = {}
    for th in sel.selected:
        try:
            result.picks[th] = run_picks(th, asof=asof_s, write=False)
        except Exception as e:
            log.warning("run daily: picks %s 실패 — %s", th, _err(e))
            errors[th] = _err(e)
    report.add(
        StepResult(
            "picks",
            "ok" if result.picks or not sel.selected else "failed",
            f"테마 {len(result.picks)}/{len(sel.selected)} 랭킹"
            + (" · 실패 " + "; ".join(f"{k} ({v})" for k, v in errors.items()) if errors else ""),
            seconds=t.seconds,
            details={"failed": errors},
        )
    )
    themes = [
        _theme_entry(th, sel, sb, result.picks.get(th), errors.get(th), asof_s)
        for th in sel.selected
    ]

    # 4) diff — 직전 다이제스트는 실제 state/daily/ 에서 읽는다 (no-write 여도)
    t = _Timer()
    baseline_error: str | None = None
    prev: tuple[str, dict[str, Any]] | None = None
    try:
        prev = previous_digest(p.daily, asof_s)
    except RunError as e:
        # 삼키되 "첫 실행" 으로 둔갑시키지 않는다 — 산출물·알림에 손상 사실이 남는다
        baseline_error = str(e)
        report.notes.append(baseline_error)
    diff = diff_digests(themes, prev, baseline_error=baseline_error, top_n=picks_per_theme)
    for te in themes:
        te["new_since_prev"] = bool(diff["first_run"]) or te["theme"] in diff["themes_entered"]
    report.add(
        StepResult(
            "diff",
            "failed" if baseline_error else "ok",
            f"직전 기준 손상 — diff 없음: {baseline_error}"
            if baseline_error
            else "첫 실행 — 기준일 없음, 전부 신규"
            if diff["first_run"]
            else f"기준 {diff['prev_asof']} · 새 항목 {len(new_item_lines(diff))}",
            seconds=t.seconds,
        )
    )

    # 5) check — 보유가 있을 때만 (msa check --daily 와 같은 경로 재사용)
    pc: dict[str, Any] | None = None
    if p.positions.exists():
        t = _Timer()
        try:
            chk, info = run_cadence_check(asof_s, mode="daily", write=write, send=send)
        except Exception as e:
            log.warning("run daily: check 실패 — %s", _err(e))
            report.add(StepResult("check", "failed", _err(e), seconds=t.seconds))
        else:
            result.check = chk
            pc = {
                "positions": len(chk.positions),
                "alerts": len(chk.alerts),
                "problems": list(chk.problems),
                "unchecked": len(chk.unchecked),
                "telegram": info.get("telegram"),
            }
            report.add(
                StepResult(
                    "check",
                    "ok",
                    f"포지션 {pc['positions']} · 알림 {pc['alerts']} · 문제 {len(chk.problems)}",
                    [rel(chk.out_dir)] if chk.out_dir else [],
                    t.seconds,
                )
            )
            for pr in chk.problems:
                report.human_todo.append(f"check 문제: {pr}")
    else:
        report.add(StepResult("check", "skipped", "state/positions.yaml 없음 — 보유 없음"))

    # 6) digest — json(기계) + md(사람) + report.txt(= md)
    t = _Timer()
    digest: dict[str, Any] = {
        "asof": asof_s,
        "generated_at": report.started_at,
        "params": dict(report.params),
        "scan": {
            "asof": scan.meta.get("asof"),
            "store_end": scan.meta.get("store_end"),
            "bucket": scan.meta.get("bucket"),
            # 다이제스트의 날짜 라벨(`asof` 위)은 **요청한 날짜**이고 데이터는 아래
            # `asof` 것이다. 둘이 갈라졌으면 갈라졌다고 적는다 (`CLAUDE.md` §2).
            "asof_requested": scan.meta.get("asof_requested"),
            "asof_clamped": scan.meta.get("asof_clamped"),
            # 합성·무료 스토어로 만든 다이제스트는 머리에 출처를 단다 (docs/28 §3.6)
            "store_note": scan.meta.get("store_note"),
        },
        "themes": themes,
        # 판별 결과의 모집단은 **상위 K 가 아니라 판별된 전부**다. 상위 K 로 세면 순위 밖의
        # 편입 가능 테마가 사라져 "통과 0개" 라는 거짓이 나온다 (2026-08-25 실측).
        "judged": [
            {
                "theme": h.theme,
                "portfolio_eligible": h.eligible,
                "trusted": h.trusted,
                "cycle_confidence": h.cycle_confidence,
                "gate": h.gate,
                "gate_rule": h.gate_rule,
                "source": h.source,
                "in_top_k": h.theme in {t.get("theme") for t in themes},
            }
            for h in all_theses(asof_s)
        ],
        "demoted": [{"theme": th, "rank": rk} for th, rk in sel.demoted],
        "diff": diff,
        "positions_check": pc,
        "note": HONESTY_HEADER,
    }
    result.digest = digest
    result.digest_md = render_digest_md(digest)
    out_dir: Path | None = None
    if write:
        out_dir = write_snapshot(
            p.daily / asof_s,
            texts={"digest.md": result.digest_md, "report.txt": result.digest_md},
            jsons={"digest.json": digest},
        )
        result.out_dir = out_dir
        report.out_dir = str(out_dir)
        outs = [rel(out_dir / "digest.md"), rel(out_dir / "digest.json")]
        report.add(StepResult("digest", "ok", "", outs, t.seconds))
    else:
        report.add(StepResult("digest", "ok", "no-write — 파일을 쓰지 않았다", seconds=t.seconds))

    # 오늘 새로 판별한 것이 있으면 **다이제스트의 판정을 갱신한다.** 안 하면 방금 편입
    # 가능이 된 테마가 오늘 리포트에는 여전히 "판별 안 함" 으로 남는다.
    newly = _research_until_eligible(
        report, digest, asof_s, enabled=research, write=write, scan=scan
    )
    if newly:
        digest["judged"] = [
            {
                "theme": h.theme,
                "portfolio_eligible": h.eligible,
                "trusted": h.trusted,
                "cycle_confidence": h.cycle_confidence,
                "gate": h.gate,
                "gate_rule": h.gate_rule,
                "source": h.source,
                "in_top_k": h.theme in {t.get("theme") for t in digest.get("themes") or []},
            }
            for h in all_theses(asof_s)
        ]
        for entry in digest.get("themes") or []:
            if entry.get("theme") in newly:
                head = thesis_head(str(entry["theme"]), asof_s)
                entry["thesis"] = {
                    "found": head.found,
                    "source": head.source or None,
                    "claim": head.claim or None,
                    "invalidations": list(head.invalidations),
                    "gate": head.gate,
                    "portfolio_eligible": head.eligible,
                    "trusted": head.trusted,
                    "cycle_confidence": head.cycle_confidence,
                    "lines": head.lines(),
                }
        result.digest_md = render_digest_md(digest)
        if write and out_dir is not None:
            write_snapshot(
                out_dir,
                texts={"digest.md": result.digest_md, "report.txt": result.digest_md},
                jsons={"digest.json": digest},
            )

    _audit_eligible(report, digest, asof_s, enabled=audit and write)
    if write and out_dir is not None and digest.get("evidence_audit"):
        write_snapshot(out_dir, jsons={"digest.json": digest})  # 실사 결과를 반영해 다시 쓴다

    # 트리아지 — **실사 뒤에 돈다.** J 축이 `evidence_audit` 을 읽으므로 순서가 규칙의
    # 일부다: 앞에 두면 오늘 실사한 결과가 오늘 점수에 안 들어간다.
    t = _Timer()
    # 트리아지 뒤 블록은 **하나씩 격리한다** (#34). 예전에는 가드가 없어 블록 하나의 예외가
    # 실행 전체를 죽였고 단계 표·README·텔레그램이 통째로 사라졌다. 이제 실패한 블록은
    # 단계 표에 `failed` 로, 다이제스트에는 사유를 든 빈 값으로 남고(`failed_blocks`),
    # 그 블록을 읽는 뒤 블록은 건너뛴 사실을 적는다. 실패가 없어도 칸은 있다 — "안 읽었다"
    # 와 "실패 0건" 은 다른 말이다 (`CLAUDE.md` §2).
    failed: dict[str, str] = {}
    digest["failed_blocks"] = failed
    # 수급 조사(L3.5) — **읽기만 한다.** 트리아지에 전달하지 않는다 (`docs/26` §3.5).
    # **레짐보다 먼저 돈다** — 레짐의 tilts 모집단이 수급 조사 대상(top-K 밖 포함)을
    # 알아야 관문⑤ 가 평가하는 모집단과 일치한다 (2026-09 리뷰).
    digest["balance"] = _guarded_block(
        report, failed, "balance", lambda: _balance_block(digest), _failed_balance
    )
    # 매크로 레짐(P2) — **읽기만 한다. 여기서 분석가를 부르지 않는다.** 주간 케이던스를
    # 일간이 대신 돌리면 크레딧이 매일 들고 같은 날 두 번 돌렸을 때 값이 갈린다
    # (`docs/25` §4.3). 없으면 계수가 전부 1.0 이고, 그 사실을 리포트가 적는다.
    # 수급 블록이 실패하면 모집단이 상위 K 로 줄 뿐 계수 자체는 맞다 — 돌리되 적는다.
    digest["regime"] = _guarded_block(
        report,
        failed,
        "regime",
        lambda: _regime_block(digest),
        _failed_regime,
        uses=("balance",),
    )
    digest["regime_tilts"] = digest["regime"]["tilts"]
    # 종목 노트(P3) — **읽기만 한다. 여기서 분석가를 부르지 않는다.** 온디맨드 케이던스를
    # 일간이 대신 돌리면 같은 종목의 판정이 매일 흔들려 사람이 무엇을 믿을지 모르게 된다.
    digest["stock_notes"] = _guarded_block(
        report, failed, "stock_notes", lambda: _stock_notes_block(digest), lambda why: {}
    )
    # 레짐·종목 노트는 트리아지의 **선택** 입력이다(없으면 R 1.0 · J = J_theme — 각 블록의
    # 기존 규약). 그 블록이 실패해도 트리아지는 돌고, 단계 사유와 블록에 그 사실이 남는다.
    # 단계 행은 아래 `triage` 단계 하나가 맡는다(`step=False`).
    digest["triage"] = _guarded_block(
        report,
        failed,
        "triage",
        lambda: build_triage_block(digest, resolutions_root=paths().evidence_resolutions),
        _failed_triage,
        uses=("regime", "stock_notes"),
        step=False,
    )
    # 리스크·PM(P4) — **점수 뒤에 붙는다. 점수를 바꾸지 않는다.** 경고를 달고 표시 슬롯을
    # 나눌 뿐이고, 자를지는 사람이 정한다 (설계 §9.3).
    digest["risk"] = _guarded_block(
        report, failed, "risk", lambda: _risk_block(digest), _failed_risk, needs=("triage",)
    )
    # 스캔 전체의 pool — 상위 K 밖인데 수급 조사가 있는 테마의 ① 관문을 채운다.
    # **조사한 테마가 관문표에서 사라지지 않게** 하는 것이 목적이다 (`msa.sector` §우주).
    digest["scan_all"] = _guarded_block(
        report, failed, "scan_all", lambda: _scan_pools(sb), lambda why: {}
    )
    # 관문 체인 — **맨 마지막이다.** 앞의 모든 블록을 읽어야 하므로 순서가 규칙이다.
    # 앞 블록 하나라도 실패했으면 돌리지 않는다: 빈 수급은 "조사 없음", 빈 레짐은
    # "역풍 아님", 빈 트리아지는 "명단 없음" 으로 읽혀 관문이 거짓 판정을 낸다.
    digest["sector"] = _guarded_block(
        report,
        failed,
        "sector",
        lambda: _sector_block(digest),
        _failed_sector,
        needs=("balance", "regime", "triage", "scan_all"),
    )
    triage_rows: list[dict[str, Any]] = digest["triage"]["rows"]
    picks_by_ticker = {
        str(pk.get("ticker")): pk
        for e in (digest.get("themes") or [])
        for pk in (e.get("picks") or [])
    }
    triage_csv: str | None = None
    if "triage" not in failed:
        try:
            triage_csv = render_triage_csv(triage_rows, picks_by_ticker)
        except Exception as e:
            # 반쯤 쓴 CSV 를 남기지 않는다 — 없는 파일이 "0행" 보다 정직하다
            log.warning("run daily: triage.csv 실패 — %s", _err(e))
            failed["triage_csv"] = _err(e)
    result.digest_md = render_digest_md(digest)
    n_ia = sum(1 for r in triage_rows if r.get("partition") == triage_mod.PARTITION_IA)
    tri_status, tri_reason = _triage_step_reason(digest, failed, n_ia)
    if write and out_dir is not None:
        texts = {"digest.md": result.digest_md, "report.txt": result.digest_md}
        if triage_csv is not None:
            texts["triage.csv"] = triage_csv
        write_snapshot(out_dir, texts=texts, jsons={"digest.json": digest})
        report.add(
            StepResult(
                "triage",
                tri_status,
                tri_reason,
                [rel(out_dir / "triage.csv")] if triage_csv is not None else [],
                t.seconds,
            )
        )
    else:
        report.add(StepResult("triage", tri_status, f"no-write — {tri_reason}", seconds=t.seconds))

    # README 블록 — 건너뛰어도 **단계로 보고한다.** 단계가 통째로 사라지면 "안 돌았다" 와
    # "돌았는데 할 게 없었다" 를 구분할 수 없다 (`CLAUDE.md` §2).
    if not write:
        report.add(StepResult("readme", "skipped", "no-write — README 를 고치지 않았다"))
    elif not update_readme:
        report.add(StepResult("readme", "skipped", "--no-readme"))
    else:
        _update_readme(report, digest, readme=readme)

    # 7) 텔레그램 (선택) — deliver 는 alerts.json 을 쓰는 계약이라 write=False 면 보내지 않는다
    if send:
        if out_dir is None:
            report.notes.append("--send 는 no-write 와 함께 쓸 수 없다 — 보내지 않았다")
        else:
            t = _Timer()
            try:
                alert = build_digest_alert(digest, date.fromisoformat(asof_s))
                dres = deliver([alert], out_dir, use_env=True)
            except Exception as e:
                # 알림 문구 위반·발신 사고가 단계 표를 지우지 않게 (#34). 다이제스트 파일은
                # 이미 다 썼다 — 못 나간 것은 텔레그램 하나다.
                log.warning("run daily: 다이제스트 알림 실패 — %s", _err(e))
                result.telegram = "failed"
                report.notes.append(f"텔레그램: failed — {_err(e)}")
                report.add(StepResult("send", "failed", _err(e), seconds=t.seconds))
            else:
                result.telegram = str(dres.status)
                report.notes.append(f"텔레그램: {dres.status}")


def _write_daily_run(report: RunReport, *, write: bool) -> None:
    """단계 표를 `state/runs/<asof>/daily-report.md`·`daily-run.json` 에 남긴다.

    월간·주간은 이미 남기는데 일간만 stdout(cron 이면 `daily.log`)에만 있었다 — 판별이
    건너뛰어졌는지, 실사가 실패했는지를 나중에 기계가 읽을 수 없었다. `state/daily/` 가 아니라
    `state/runs/` 에 쓰는 이유: 스캔 중단 때도 남겨야 하는데, `state/daily/<asof>/` 는 다이제스트의
    자리라 거기에 파일이 생기면 다음 날 diff 의 기준이 흔들린다.

    Args:
        report: 기록할 단계 장부. 쓰기에 실패하면 사유를 `notes` 에 더한다.
        write: 거짓이면 아무것도 하지 않는다.
    """
    if not write:
        return
    try:
        write_run_files(report, paths().runs, "daily-report.md")
    except OSError as e:  # 기록 실패가 다이제스트를 죽이지 않게 — stdout 에는 남는다
        log.warning("run daily: 단계 표를 쓰지 못했다 — %s", e)
        report.notes.append(f"단계 표를 쓰지 못했다 — {e}")


__all__ = [
    "ALERT_CELLS",
    "DAILY_STEPS",
    "HONESTY_HEADER",
    "NO_THESIS_NOTE",
    "PICK_COLUMNS",
    "TELEGRAM_MAX_CHARS",
    "DailyResult",
    "build_digest_alert",
    "diff_digests",
    "excluded_lines_md",
    "new_item_lines",
    "previous_digest",
    "render_digest_md",
    "roster_table_md",
    "run_daily",
]
