"""`state/positions.yaml` · `watchlist.yaml` · `rejections.yaml` — 타입 있는 로드/저장.

스키마는 `docs/09-operations.md` §4 (+ "구현 노트 (M8)"). 세 파일의 성격이 다르다:

| 파일 | 누가 쓰나 | 수정 규칙 |
|---|---|---|
| `positions.yaml` | L5 매매계획 → 사람이 체결 반영 · `msa check` 는 **읽기만** | 자유 |
| `watchlist.yaml` | L3/L4 (contested · 범위 밖) · 사람 | 자유 |
| `rejections.yaml` | 스캔이 행 추가 · 분기 감사가 `r_12m`/`r_24m` 채움 | **기각 시점 필드 불변** |

`rejections.yaml` 은 저장 시 이전 파일과 대조해 위반이면 예외를 던진다.

`rejections.yaml` 의 불변성은 "행 추가는 자유, 기존 행의 `path`~`scan` 은 수정 불가,
`r_12m`·`r_24m` 은 null → 값 한 번만" 이다. 값이 들어간 뒤 다시 바꾸는 것도 거부한다 —
사후 수익률을 고쳐 쓰는 순간 대장이 감사 기록이 아니게 된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal, get_args

import yaml

from msa.coerce import opt_date, require
from msa.errors import Immutable, RefusedInput
from msa.io import dump_yaml, load_yaml, to_plain
from msa.thesis import REJECTION_PATHS

# 열거형은 `Literal` 타입 한 곳에만 적고, 런타임 검사는 `get_args` 로 같은 값을 본다.
Role = Literal["anchor", "torque"]
#: `proposed` = L5 `msa portfolio --emit-positions` 가 낸 **미체결 제안** (`l5/positions.py`).
#: `msa check` 는 이 행을 점검하지 않고 "미체결 제안 — 집행은 사람이" 로만 적는다.
#: 사람이 체결을 반영하고 `open` 으로 올릴 때 `thesis_snapshot`·`journal_entry` 가 필수가 된다.
PositionStatus = Literal["proposed", "open", "closed"]
TpLevelName = Literal["tp1", "tp2", "runner"]
#: Tier-2 유효 스탑의 근거. `docs/07` §4 는 두 규칙 중 **먼저 오는 쪽**이라 선언했으므로
#: 자본 8% 규칙이 이긴 행도 표현할 수 있어야 한다 (`capital_8pct`). `breakeven` 은 TP1 뒤 전환.
Tier2Basis = Literal["avg_minus_35", "capital_8pct", "breakeven"]
WatchReason = Literal["contested", "axis1_unavailable", "awaiting_condition", "human"]
ROLES: tuple[str, ...] = get_args(Role)
POSITION_STATUSES: tuple[str, ...] = get_args(PositionStatus)
TP_LEVELS: tuple[str, ...] = get_args(TpLevelName)
TIER2_BASES: tuple[str, ...] = get_args(Tier2Basis)
WATCH_REASONS: tuple[str, ...] = get_args(WatchReason)


class StateFileError(RefusedInput, ValueError):
    """스키마 위반 — 조용히 넘어가지 않는다 (`CLAUDE.md` §2)."""


class ImmutableRowChanged(Immutable, StateFileError):
    """`rejections.yaml` 의 기각 시점 필드를 바꾸려 했다."""


def _d(v: Any, ctx: str = "state") -> date | None:
    """None/"" → None, ISO 날짜 → `date`. **틀린 문자열은 거부한다** — `opt_date` 의 "모르면 None"
    을 그대로 쓰면 `opened_at: 2026/09/01` 이 조용히 `date.min` 이 된다 (`CLAUDE.md` §2).

    Args:
        v: YAML 에서 읽은 값 (`date`, ISO 문자열, None, "").
        ctx: 오류 문구 앞에 붙일 위치 표시.

    Returns:
        `date`. 값이 None 이거나 "" 이면 None.

    Raises:
        StateFileError: 값이 있는데 `YYYY-MM-DD` 날짜로 읽을 수 없을 때.
    """
    if v is None or v == "":
        return None
    d = opt_date(v)
    if d is None:
        raise StateFileError(f"{ctx}: 날짜 형식이 아니다 {v!r} (YYYY-MM-DD)")
    return d


def _req(d: dict[str, Any], key: str, ctx: str) -> Any:
    """필수 필드를 꺼낸다 — 없거나 비면 `StateFileError`.

    Args:
        d: YAML 에서 읽은 행.
        key: 필드 이름.
        ctx: 오류 문구 앞에 붙일 위치 표시.

    Returns:
        `d[key]` 의 값.

    Raises:
        StateFileError: 키가 없거나 값이 None·빈 문자열·NaN 일 때 (`msa.coerce.require`).
    """
    return require(d, key, ctx, StateFileError)


def _opt_float(v: Any) -> float | None:
    """None 은 그대로, 그 밖에는 `float` 로 바꾼다.

    Args:
        v: 숫자 또는 None.

    Returns:
        `float(v)`, 또는 `v` 가 None 이면 None.
    """
    return None if v is None else float(v)


# ---------------------------------------------------------------------------
# positions.yaml
# ---------------------------------------------------------------------------


@dataclass
class LadderStep:
    """사다리 한 단. `trigger_pct` 는 초기 진입가 대비 하락률(양수, 예 0.13). 1단은 0.

    Attributes:
        step: 단 번호 (1부터).
        weight: 목표 비중 대비 이 단의 배분 (예 0.50).
        trigger_pct: 초기 진입가 대비 하락률 (양수). 1단은 0.
        trigger_price: 발동 가격 = 초기가 × (1 − trigger_pct). 1단은 진입가.
        filled_date: 체결일. 미체결이면 None.
        filled_price: 체결가. 미체결이면 None.
        filled_shares: 체결 주식 수. 미체결이면 None.
    """

    step: int
    weight: float  # 목표 비중 대비 배분 (예 0.50)
    trigger_pct: float
    trigger_price: float | None = None  # 초기가 × (1 − trigger_pct). 1단은 진입가
    filled_date: date | None = None
    filled_price: float | None = None
    filled_shares: float | None = None

    @property
    def filled(self) -> bool:
        """체결가가 적혀 있으면 True."""
        return self.filled_price is not None


@dataclass
class TpLevel:
    """익절 단계 (docs/07 §5). `price` 가 있으면 기계가 가격 조건을 본다.

    `condition` 은 사람이 읽는 문구 (예 "밸류 P50 회복 또는 +2R"). 밸류 백분위 조건은 가격이
    아니므로 `manual` 로 분류된다 — 가격 조건(+2R · 직전 고점 50%)만 `price` 로 환산해 둔다.

    Attributes:
        level: 단계 이름 (`tp1`·`tp2`·`runner`).
        fraction: 이 단계에서 정리할 물량 비율 (예 1/3).
        condition: 사람이 읽는 조건 문구.
        price: 가격 조건을 환산한 가격. 가격 조건이 아니면 None.
        filled_date: 체결일. 미체결이면 None.
        filled_price: 체결가. 미체결이면 None.
    """

    level: TpLevelName
    fraction: float  # 물량 (1/3)
    condition: str
    price: float | None = None
    filled_date: date | None = None
    filled_price: float | None = None

    @property
    def filled(self) -> bool:
        """체결가가 적혀 있으면 True."""
        return self.filled_price is not None


@dataclass
class Position:
    """보유 포지션 1건 = 종목 1개. 같은 테마의 종목이 여럿이면 행이 여럿이다.

    `msa check` 가 쓰는 필드 (docs/09 §4 구현 노트 M8):
      ticker · theme · role · target_weight · opened_at · entry_price · ladder[] ·
      tier2_stop_price · tier2_basis · time_stop_date · horizon_months · tp[] ·
      runner_trail_pct · thesis_snapshot · journal_entry · status

    `status: proposed` 행은 L5 제안(`l5/positions.py`)이다 — 체결·저널이 없으므로 점검하지 않는다.

    Attributes:
        ticker: 종목 티커 (대문자).
        theme: 소속 테마 키.
        role: `anchor` 또는 `torque`.
        target_weight: 목표 비중.
        opened_at: 진입일.
        entry_price: 1단 진입가 (사다리·Tier-2 '초기가 대비 %' 의 기준).
        ladder: 사다리 단 목록 (비지 않는다).
        tier2_stop_price: Tier-2 스탑 가격 (평단 −35%, TP1 후 본전으로 상향).
        time_stop_date: 시간 스탑일 (opened_at + horizon 상한 개월).
        horizon_months: `(하한, 상한)` 개월.
        thesis_snapshot: thesis 스냅샷 상대 경로. `proposed` 만 None 허용.
        journal_entry: 저널 항목 상대 경로. `proposed` 만 None 허용.
        tier2_basis: Tier-2 유효 스탑의 근거 (`TIER2_BASES` 중 하나).
        tp: 익절 단계 목록.
        runner_trail_pct: 러너 트레일링 스탑 비율 (고점 대비).
        runner_ma_weeks: 러너 이동평균 주 수.
        status: `proposed`·`open`·`closed`.
        closed_at: 청산일. 열려 있으면 None.
        note: 자유 메모.
    """

    ticker: str
    theme: str
    role: Role
    target_weight: float
    opened_at: date
    entry_price: float  # 1단 진입가 (사다리·Tier-2 '초기가 대비 %' 의 기준)
    ladder: list[LadderStep]
    tier2_stop_price: float  # 평단 −35% 를 가격으로 (TP1 후 본전으로 상향)
    time_stop_date: date  # opened_at + horizon 상한 개월
    horizon_months: tuple[int, int]
    thesis_snapshot: str | None  # journal/....thesis.yaml (상대 경로). `proposed` 만 None 허용
    journal_entry: str | None  # journal/....md. `proposed` 만 None 허용
    tier2_basis: Tier2Basis = "avg_minus_35"
    tp: list[TpLevel] = field(default_factory=list)
    runner_trail_pct: float = 0.25
    runner_ma_weeks: int = 10
    status: PositionStatus = "open"
    closed_at: date | None = None
    note: str = ""

    @property
    def avg_price(self) -> float | None:
        """체결된 사다리 단의 비중 가중 평단. 체결이 없으면 None."""
        fills = [(s.weight, s.filled_price) for s in self.ladder if s.filled_price is not None]
        if not fills:
            return None
        w = sum(f[0] for f in fills)
        return sum(a * b for a, b in fills) / w if w > 0 else None

    @property
    def tp1_filled(self) -> bool:
        """`tp1` 단계가 체결됐으면 True."""
        return any(t.level == "tp1" and t.filled for t in self.tp)


def _ladder_from(d: dict[str, Any], ctx: str) -> LadderStep:
    """YAML 행 하나를 `LadderStep` 으로 읽는다.

    Args:
        d: 사다리 단 dict. `step`·`weight`·`trigger_pct` 는 필수.
        ctx: 오류 문구 앞에 붙일 위치 표시.

    Returns:
        읽은 `LadderStep`.

    Raises:
        StateFileError: 필수 필드가 없거나 날짜 형식이 틀릴 때.
    """
    return LadderStep(
        step=int(_req(d, "step", ctx)),
        weight=float(_req(d, "weight", ctx)),
        trigger_pct=float(_req(d, "trigger_pct", ctx)),
        trigger_price=_opt_float(d.get("trigger_price")),
        filled_date=_d(d.get("filled_date"), ctx),
        filled_price=_opt_float(d.get("filled_price")),
        filled_shares=_opt_float(d.get("filled_shares")),
    )


def _tp_from(d: dict[str, Any], ctx: str) -> TpLevel:
    """YAML 행 하나를 `TpLevel` 로 읽는다. `fraction` 이 없으면 1/3.

    Args:
        d: 익절 단계 dict. `level`·`condition` 은 필수.
        ctx: 오류 문구 앞에 붙일 위치 표시.

    Returns:
        읽은 `TpLevel`.

    Raises:
        StateFileError: 필수 필드가 없거나, `level` 이 `TP_LEVELS` 밖이거나,
            날짜 형식이 틀릴 때.
    """
    lvl = _req(d, "level", ctx)
    if lvl not in TP_LEVELS:
        raise StateFileError(f"{ctx}: tp.level 값 불가 {lvl!r}")
    return TpLevel(
        level=lvl,
        fraction=float(d.get("fraction", 1 / 3)),
        condition=str(_req(d, "condition", ctx)),
        price=_opt_float(d.get("price")),
        filled_date=_d(d.get("filled_date"), ctx),
        filled_price=_opt_float(d.get("filled_price")),
    )


def position_from_dict(d: dict[str, Any]) -> Position:
    """`positions.yaml` 의 행 하나를 검증하며 `Position` 으로 읽는다.

    티커는 대문자로 바꾼다. `thesis_snapshot`·`journal_entry` 는 `status: proposed` 일 때만
    비워 둘 수 있다.

    Args:
        d: 포지션 dict.

    Returns:
        읽은 `Position`.

    Raises:
        StateFileError: 필수 필드가 없거나, `role`·`tier2_basis`·`status`·`tp.level` 값이
            허용 밖이거나, `horizon_months` 가 두 원소가 아니거나, `ladder` 가 비었거나,
            날짜 형식이 틀릴 때.
    """
    ctx = f"positions[{d.get('ticker', '?')}]"
    role = _req(d, "role", ctx)
    if role not in ROLES:
        raise StateFileError(f"{ctx}: role 값 불가 {role!r}")
    hz = _req(d, "horizon_months", ctx)
    if not (isinstance(hz, list | tuple) and len(hz) == 2):
        raise StateFileError(f"{ctx}: horizon_months 는 [하한, 상한] 이어야 한다")
    ladder = [_ladder_from(x, ctx) for x in _req(d, "ladder", ctx)]
    if not ladder:
        raise StateFileError(f"{ctx}: ladder 가 비어 있다")
    basis = d.get("tier2_basis", "avg_minus_35")
    if basis not in TIER2_BASES:
        raise StateFileError(f"{ctx}: tier2_basis 값 불가 {basis!r}")
    status = d.get("status", "open")
    if status not in POSITION_STATUSES:
        raise StateFileError(f"{ctx}: status 값 불가 {status!r}")
    # 저널 링크는 `open`·`closed` 에 필수다 — `proposed`(미체결 제안) 만 비워 둘 수 있다.
    # 제안을 `open` 으로 올리는 사람이 채운다 (`state/portfolio/<date>/positions-proposal.md`).
    snap: str | None
    entry: str | None
    if status == "proposed":
        snap = None if d.get("thesis_snapshot") in (None, "") else str(d["thesis_snapshot"])
        entry = None if d.get("journal_entry") in (None, "") else str(d["journal_entry"])
    else:
        snap = str(_req(d, "thesis_snapshot", ctx))
        entry = str(_req(d, "journal_entry", ctx))
    return Position(
        ticker=str(_req(d, "ticker", ctx)).upper(),
        theme=str(_req(d, "theme", ctx)),
        role=role,
        target_weight=float(_req(d, "target_weight", ctx)),
        opened_at=_d(_req(d, "opened_at", ctx), ctx) or date.min,
        entry_price=float(_req(d, "entry_price", ctx)),
        ladder=ladder,
        tier2_stop_price=float(_req(d, "tier2_stop_price", ctx)),
        tier2_basis=basis,
        time_stop_date=_d(_req(d, "time_stop_date", ctx), ctx) or date.min,
        horizon_months=(int(hz[0]), int(hz[1])),
        tp=[_tp_from(x, ctx) for x in d.get("tp", []) or []],
        runner_trail_pct=float(d.get("runner_trail_pct", 0.25)),
        runner_ma_weeks=int(d.get("runner_ma_weeks", 10)),
        thesis_snapshot=snap,
        journal_entry=entry,
        status=status,
        closed_at=_d(d.get("closed_at"), ctx),
        note=str(d.get("note", "")),
    )


@dataclass
class PositionsFile:
    """`positions.yaml` 전체.

    Attributes:
        asof: 파일 기준일.
        positions: 포지션 행 목록 (상태 무관).
    """

    asof: date
    positions: list[Position]

    def open_positions(self) -> list[Position]:
        """`status: open` 인 포지션만.

        Returns:
            열린 포지션 목록 (파일 순서).
        """
        return [p for p in self.positions if p.status == "open"]

    def proposed_positions(self) -> list[Position]:
        """L5 가 낸 미체결 제안 — 점검 대상이 아니다 (`check.run_check` 가 목록만 적는다).

        Returns:
            `status: proposed` 인 포지션 목록 (파일 순서).
        """
        return [p for p in self.positions if p.status == "proposed"]


def _load_yaml(path: Path) -> Any:
    """YAML 파일을 읽는다.

    Args:
        path: 읽을 파일.

    Returns:
        파싱한 객체. 파일이 없으면(또는 비면) None.

    Raises:
        StateFileError: YAML 문법이 깨졌거나 같은 키가 두 번 있을 때.
    """
    if not path.exists():
        return None
    # 제안 파일을 `positions:` 머리까지 붙여 넣으면 같은 키가 둘이 된다. 기본 로더는 앞의
    # 보유 종목을 말없이 지운다 — 그러면 그 종목의 스탑이 점검되지 않는다.
    try:
        return load_yaml(path)
    except yaml.YAMLError as e:
        raise StateFileError(f"{path}: YAML 을 읽지 못했다 — {e}") from e


def load_positions(path: Path) -> PositionsFile:
    """없으면 빈 파일로 취급한다 — 포지션이 없는 것은 결측이 아니라 사실이다.

    Args:
        path: `positions.yaml` 경로.

    Returns:
        읽은 `PositionsFile`. 파일이 없거나 `asof` 가 비면 기준일은 오늘.

    Raises:
        StateFileError: 최상위가 `positions` 키를 가진 매핑이 아니거나, 행이 스키마를
            어길 때.
    """
    raw = _load_yaml(path)
    if raw is None:
        return PositionsFile(asof=date.today(), positions=[])
    if not isinstance(raw, dict) or "positions" not in raw:
        raise StateFileError(f"{path}: 최상위에 `asof` 와 `positions` 가 있어야 한다")
    return PositionsFile(
        asof=_d(raw.get("asof"), str(path)) or date.today(),
        positions=[position_from_dict(x) for x in raw["positions"] or []],
    )


def save_positions(path: Path, pf: PositionsFile) -> None:
    """`PositionsFile` 을 YAML 로 쓴다 (상위 디렉터리가 없으면 만든다). 검증은 하지 않는다.

    Args:
        path: 쓸 경로.
        pf: 쓸 내용.
    """
    dump_yaml(path, {"asof": pf.asof, "positions": pf.positions})


# ---------------------------------------------------------------------------
# watchlist.yaml
# ---------------------------------------------------------------------------


@dataclass
class WatchItem:
    """편입 전 관찰 테마 + 대기 조건 (docs/09 §4). contested 는 여기만 올라간다 (04 §3.1).

    Attributes:
        theme: 테마 키.
        added_at: 관찰 목록에 올린 날.
        reason: 올린 이유 (`WATCH_REASONS` 중 하나).
        waiting_condition: 무엇이 관측되면 재검토하는가. 비면 거부된다.
        scan: 근거 스캔 경로 (`state/scans/<date>/`).
        thesis_snapshot: thesis 스냅샷 경로. 없으면 None.
        journal: 저널 항목 경로. 없으면 None.
        scoreboard_rank: 그 스캔의 스코어보드 순위. 없으면 None.
        note: 자유 메모.
    """

    theme: str
    added_at: date
    reason: WatchReason
    waiting_condition: str  # 무엇이 관측되면 재검토하는가 — 비면 관찰이 아니라 방치다
    scan: str  # state/scans/<date>/
    thesis_snapshot: str | None = None
    journal: str | None = None
    scoreboard_rank: int | None = None
    note: str = ""


def watch_from_dict(d: dict[str, Any]) -> WatchItem:
    """`watchlist.yaml` 의 행 하나를 검증하며 `WatchItem` 으로 읽는다.

    Args:
        d: 관찰 항목 dict.

    Returns:
        읽은 `WatchItem` (`waiting_condition` 은 앞뒤 공백을 자른 값).

    Raises:
        StateFileError: 필수 필드가 없거나, `reason` 이 허용 밖이거나,
            `waiting_condition` 이 공백뿐이거나, 날짜 형식이 틀릴 때.
    """
    ctx = f"watchlist[{d.get('theme', '?')}]"
    reason = _req(d, "reason", ctx)
    if reason not in WATCH_REASONS:
        raise StateFileError(f"{ctx}: reason 값 불가 {reason!r}")
    cond = str(_req(d, "waiting_condition", ctx)).strip()
    if not cond:
        raise StateFileError(f"{ctx}: waiting_condition 이 비어 있다")
    return WatchItem(
        theme=str(_req(d, "theme", ctx)),
        added_at=_d(_req(d, "added_at", ctx), ctx) or date.min,
        reason=reason,
        waiting_condition=cond,
        scan=str(_req(d, "scan", ctx)),
        thesis_snapshot=d.get("thesis_snapshot"),
        journal=d.get("journal"),
        scoreboard_rank=None if d.get("scoreboard_rank") is None else int(d["scoreboard_rank"]),
        note=str(d.get("note", "")),
    )


def load_watchlist(path: Path) -> list[WatchItem]:
    """`watchlist.yaml` 을 읽는다. 최상위가 `watchlist` 매핑이거나 맨 리스트여도 된다.

    Args:
        path: `watchlist.yaml` 경로.

    Returns:
        관찰 항목 목록. 파일이 없으면 빈 리스트.

    Raises:
        StateFileError: 최상위가 매핑인데 `watchlist` 키가 없거나, 행이 스키마를 어길 때.
    """
    raw = _load_yaml(path)
    if raw is None:
        return []
    if isinstance(raw, dict) and "watchlist" not in raw:
        raise StateFileError(f"{path}: 최상위에 `watchlist` 가 있어야 한다")
    items = raw["watchlist"] if isinstance(raw, dict) else raw
    return [watch_from_dict(x) for x in items or []]


def save_watchlist(path: Path, items: list[WatchItem]) -> None:
    """관찰 목록을 쓴다. 다시 읽지 못할 행이 있으면 **쓰지 않는다.**

    Args:
        path: 쓸 경로.
        items: 쓸 관찰 항목.

    Raises:
        StateFileError: 행이 `load_watchlist` 의 스키마를 어길 때.
    """
    for item in items:
        watch_from_dict(to_plain(item))
    dump_yaml(path, {"watchlist": items})


# ---------------------------------------------------------------------------
# rejections.yaml — 기각 대장
# ---------------------------------------------------------------------------

#: 기각 시점 필드 — 한 번 쓰면 바꾸지 않는다 (docs/09 §4 "path 이하 scan 까지" + 식별자).
IMMUTABLE_FIELDS: tuple[str, ...] = (
    "theme",
    "rejected_at",
    "path",
    "reason",
    "cycle_confidence",
    "scoreboard_rank",
    "journal",
    "scan",
)
FILLABLE_FIELDS: tuple[str, ...] = ("r_12m", "r_24m")


@dataclass
class Rejection:
    """기각 대장 한 행. **필드 순서가 `rejections.yaml` 행 모양이다** —
    `l3.gates.rejection_row` 가 이 순서로 키를 낸다. 바꾸지 않는다.

    Attributes:
        theme: 테마 키.
        rejected_at: 기각일.
        path: 기각 경로 (`REJECTION_PATHS` 중 하나).
        reason: 기각 이유.
        cycle_confidence: 기각 시점의 사이클 확신도. 없으면 None (그래도 키는 적는다).
        scoreboard_rank: 기각 시점의 스코어보드 순위. 없으면 None.
        journal: 저널 항목 경로.
        scan: 근거 스캔 경로.
        r_12m: 기각 후 12개월 수익률. 분기 감사가 한 번만 채운다.
        r_24m: 기각 후 24개월 수익률. 분기 감사가 한 번만 채운다.
        axis_verdicts: 축별 판정 스냅샷. 있으면 불변 필드로 취급한다.
    """

    theme: str
    rejected_at: date
    path: str  # REJECTION_PATHS
    reason: str
    cycle_confidence: float | None
    scoreboard_rank: int | None
    journal: str
    scan: str
    r_12m: float | None = None
    r_24m: float | None = None
    #: 축별 판정 스냅샷 — (a)(b) 집계용. 선택이지만 있으면 불변 필드로 취급한다.
    axis_verdicts: dict[str, str] | None = None

    @property
    def key(self) -> tuple[str, str]:
        """행 식별자 `(theme, rejected_at ISO 문자열)`."""
        return (self.theme, self.rejected_at.isoformat())


def rejection_from_dict(d: dict[str, Any]) -> Rejection:
    """`rejections.yaml` 의 행 하나를 검증하며 `Rejection` 으로 읽는다.

    Args:
        d: 기각 행 dict.

    Returns:
        읽은 `Rejection`.

    Raises:
        StateFileError: 필수 필드가 없거나, `path` 가 `REJECTION_PATHS` 밖이거나,
            `cycle_confidence` 키 자체가 없거나(null 은 허용), 날짜 형식이 틀릴 때.
    """
    ctx = f"rejections[{d.get('theme', '?')}@{d.get('rejected_at', '?')}]"
    path = _req(d, "path", ctx)
    if path not in REJECTION_PATHS:
        raise StateFileError(f"{ctx}: path 값 불가 {path!r} (허용 {REJECTION_PATHS})")
    if "cycle_confidence" not in d:
        raise StateFileError(f"{ctx}: cycle_confidence 는 값 또는 null 로 반드시 적는다")
    c = d["cycle_confidence"]
    return Rejection(
        theme=str(_req(d, "theme", ctx)),
        rejected_at=_d(_req(d, "rejected_at", ctx), ctx) or date.min,
        path=path,
        reason=str(_req(d, "reason", ctx)),
        cycle_confidence=_opt_float(c),
        scoreboard_rank=None if d.get("scoreboard_rank") is None else int(d["scoreboard_rank"]),
        journal=str(_req(d, "journal", ctx)),
        scan=str(_req(d, "scan", ctx)),
        r_12m=_opt_float(d.get("r_12m")),
        r_24m=_opt_float(d.get("r_24m")),
        axis_verdicts=d.get("axis_verdicts"),
    )


def load_rejections(path: Path) -> list[Rejection]:
    """`rejections.yaml` 을 읽는다. 최상위가 `rejections` 매핑이거나 맨 리스트여도 된다.

    Args:
        path: `rejections.yaml` 경로.

    Returns:
        기각 행 목록. 파일이 없으면 빈 리스트.

    Raises:
        StateFileError: 최상위가 매핑인데 `rejections` 키가 없거나, 행이 스키마를 어길 때.
    """
    raw = _load_yaml(path)
    if raw is None:
        return []
    if isinstance(raw, dict) and "rejections" not in raw:
        raise StateFileError(f"{path}: 최상위에 `rejections` 가 있어야 한다")
    rows = raw["rejections"] if isinstance(raw, dict) else raw
    return [rejection_from_dict(x) for x in rows or []]


def _immutable_view(r: Rejection) -> dict[str, Any]:
    """불변 필드(`IMMUTABLE_FIELDS` + `axis_verdicts`)만 뽑은 비교용 dict.

    Args:
        r: 기각 행.

    Returns:
        필드 이름 → 평범한 값(`to_plain`) dict.
    """
    v = {k: to_plain(getattr(r, k)) for k in IMMUTABLE_FIELDS}
    v["axis_verdicts"] = r.axis_verdicts
    return v


def check_rejections_append_only(previous: list[Rejection], new: list[Rejection]) -> None:
    """`previous` 의 모든 행이 `new` 에 있고 불변 필드가 같고, 채워진 r_* 가 바뀌지 않았는가.

    행은 `(theme, rejected_at)` 키로 맞춘다. 새 행 추가와 null → 값 채움은 허용한다.

    Args:
        previous: 저장돼 있던 행들.
        new: 저장하려는 행들.

    Raises:
        ImmutableRowChanged: 이전 행이 사라졌거나, 불변 필드가 바뀌었거나, 이미 채워진
            `r_12m`·`r_24m` 이 바뀌었을 때.
        StateFileError: `new` 에 `(theme, rejected_at)` 중복 행이 있을 때.
    """
    by_key = {r.key: r for r in new}
    for old in previous:
        cur = by_key.get(old.key)
        if cur is None:
            raise ImmutableRowChanged(f"기각 대장 행 삭제 불가: {old.key}")
        if _immutable_view(old) != _immutable_view(cur):
            raise ImmutableRowChanged(
                f"기각 대장 행 {old.key} 의 기각 시점 필드가 바뀌었다 — "
                f"{_immutable_view(old)} → {_immutable_view(cur)}"
            )
        for f in FILLABLE_FIELDS:
            ov, nv = getattr(old, f), getattr(cur, f)
            if ov is not None and nv != ov:
                raise ImmutableRowChanged(
                    f"기각 대장 행 {old.key} 의 {f} 는 이미 {ov} 로 채워졌다 → {nv} 로 바꿀 수 없다"
                )
    keys = [r.key for r in new]
    if len(keys) != len(set(keys)):
        raise StateFileError("기각 대장에 (theme, rejected_at) 중복 행이 있다")


def save_rejections(path: Path, rows: list[Rejection]) -> None:
    """이전 파일과 대조해 불변 규칙을 확인한 뒤에만 쓴다.

    Args:
        path: `rejections.yaml` 경로.
        rows: 저장할 전체 행 (이전 행 포함).

    Raises:
        ImmutableRowChanged: append-only 규칙을 어길 때 (`check_rejections_append_only`).
        StateFileError: 중복 행이 있거나, `path` 값이 `REJECTION_PATHS` 밖이거나,
            이전 파일이 스키마를 어길 때.
    """
    previous = load_rejections(path)
    check_rejections_append_only(previous, rows)
    for r in rows:
        if r.path not in REJECTION_PATHS:
            raise StateFileError(f"path 값 불가 {r.path!r}")
    dump_yaml(path, {"rejections": rows})
