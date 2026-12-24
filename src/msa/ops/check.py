"""`msa check` — 보유 포지션의 트리거·무효화·스탑·사다리·TP 점검 (`docs/09` §1·§3, `docs/07` §3~§5).

입력은 `state/positions.yaml` (`state_files.Position`) 과 각 포지션의 thesis 스냅샷(저널)이다.
출력은 `state/checks/<date>/report.txt` · `alerts.json` · 테마별 점검 저널 초안
(`journal-draft-<theme>-<daily|weekly>.yaml`). **주문은 내지 않는다** (`CLAUDE.md` §8) — 이
모듈은 조건이 충족됐다는 사실을 측정해 적을 뿐이다.

무엇을 기계가 보고 무엇을 사람이 보는가:

| 항목 | 기계 | 사람 (`manual`) |
|---|---|---|
| 트리거·무효화 | `check:` 블록이 있는 항목 (가격 DSL, 아래) | `check:` 없는 항목 — 전부 목록으로 |
| Tier-2 자본 스탑 | 종가 ≤ 스탑가 (TP1 후엔 본전) | — |
| 사다리 n단 | 가격(초기가 대비 −x%) **AND** 논지(무효화 0건 · 트리거 ≥1) | 논지의 `manual` 해석 |
| 시간 스탑 | 30일 전 예고 · 경과 여부 · 충족 트리거 0건 여부 | — |
| TP | `price` 가 있는 단계(+2R · 직전 고점 50%) · 러너 트레일/10주선 | 밸류 백분위(P50·P75) 조건 |

가격 DSL (`thesis.triggers[*].check` / `invalidations[*].check`):

```yaml
check: {kind: price_below, ticker: URA, level: 70, days: 63}   # 종가 < level 이 days 거래일 연속
check: {kind: price_above, ticker: CCJ, level: 60, days: 1}
check: {kind: drawdown_from_high, ticker: CCJ, pct: 0.30, lookback_days: 252}  # 고점 대비 −30% 이상
```

그 외(`kind: manual` 또는 `check` 없음)는 전부 `manual` 이다. "심리 개선" 같은 것은 트리거가
아니므로 DSL 이 없다는 것 자체가 신호다 — 리포트가 manual 비율을 센다.

상태의 출처: 트리거/무효화의 **현재 상태**는 가장 최근 점검 저널 항목(front matter 의 `after`)에서,
없으면 thesis 스냅샷의 `status` 에서 온다. 기계가 이번 점검에서 새로 판정한 것은 리포트와 저널
초안에 "변화" 로 표시되고, 사람이 저널 항목을 추가해 확정한다 — 기계는 저널을 쓰지 않는다.

사다리 3단의 "트리거 진행 중" 은 **충족 ≥1 AND 2단 체결 완료** 로 읽는다 (07 §3 표의 2단 조건을
상속).
이 해석은 선언이다 — 데이터로 고른 것이 아니다.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

import pandas as pd
import yaml

from msa.doctor import STORE_LAG_WARN_DAYS
from msa.errors import RefusedInput
from msa.fmt import pct
from msa.io import atomic_write_text, to_plain, write_snapshot, yaml_text
from msa.l5.ladders import tier2_rules
from msa.ops.alerts import Alert, AlertKind, WordingViolation, format_alert
from msa.ops.journal import load_entries, load_snapshot
from msa.ops.state_files import Position, PositionsFile, load_positions

TIME_STOP_WARN_DAYS = 30
#: 마지막 종가가 기준일보다 이만큼(달력일) 넘게 앞이면 문제로 적는다. `msa doctor` 의 스토어
#: 최신도 경고와 같은 값이다 — 주말·연휴를 품고, 새 판정 기준이 아니다.
PRICE_STALE_DAYS = STORE_LAG_WARN_DAYS
#: 거래일 수를 읽어 올 달력일로 바꾸는 비율 (미국 시장 한 해 ≈ 252 거래일 / 365 달력일).
#: 판정 기준이 아니라 **읽어 올 양**이다 — 모자라면 `_eval_check`·러너가 "평가 불가" 로 적는다.
_CAL_PER_TRADING_DAY = 365 / 252
#: 연휴가 몰린 구간을 덮는 여유 달력일 (역시 읽는 양만 늘린다).
_WINDOW_SLACK_DAYS = 14
# Tier-2 임계는 `l5.ladders.TIER2_FROM_AVG` 가 단일 출처다. 여기서 별칭을 두지 않는다 —
# 별칭은 아무도 쓰지 않은 채 "여기도 정의가 있다" 는 인상만 준다 (2026-08-25 삭제).

# ---------------------------------------------------------------------------
# 가격 소스 계약 — Store 든 합성이든 같은 모양
# ---------------------------------------------------------------------------


class PriceSource(Protocol):
    """`msa check` 가 쓰는 가격 소스의 모양 — 스토어든 합성이든 같다."""

    def closes(self, ticker: str, end: date) -> pd.Series:
        """`end` 까지의 조정 종가 (index: Timestamp 오름차순). 없으면 빈 Series.

        Args:
            ticker: 티커.
            end: 마지막 날짜 (포함).

        Returns:
            종가 시계열.
        """
        ...


class DictPriceSource:
    """테스트·오프라인용: {ticker: Series}."""

    def __init__(self, data: dict[str, pd.Series]) -> None:
        """티커를 대문자로, 시계열을 인덱스 오름차순으로 맞춰 잡는다.

        Args:
            data: 티커 → 종가 시계열 (index: Timestamp).
        """
        self.data = {k.upper(): v.sort_index() for k, v in data.items()}

    def closes(self, ticker: str, end: date) -> pd.Series:
        """`end` 까지 자른 종가. 티커는 대소문자를 가리지 않는다.

        Args:
            ticker: 티커.
            end: 마지막 날짜 (포함).

        Returns:
            종가 시계열. 없는 티커면 빈 Series.
        """
        s = self.data.get(ticker.upper())
        if s is None:
            return pd.Series(dtype=float)
        return s.loc[: pd.Timestamp(end)]


class StorePriceSource:
    """DuckDB 스토어 (`msa.data.store.Store`) 래퍼. 폐지 종목도 읽힌다.

    `prefetch(tickers, end)` 를 먼저 부르면 한 질의(`ticker, date, close` 세 열)로 전부 읽어 두고
    `closes()` 는 그 메모를 돌려준다 — `run_check` 가 포지션·DSL 티커를 모아 한 번 부른다.
    메모에 없는 티커(또는 다른 `end`)는 종목별로 읽는다 (결과는 같다).
    """

    def __init__(self, store: Any, lookback_days: int = 400) -> None:
        """스토어와 조회 창을 잡는다. 메모는 비어 있다.

        Args:
            store: `msa.data.store.Store` (또는 같은 `prices` 메서드를 가진 객체).
            lookback_days: `end` 에서 거슬러 읽을 달력일 수 (기본값). 포지션·DSL 이 더 긴
                이력을 요구하면 `run_check` 가 `ensure_lookback` 으로 늘린다.
        """
        self.store = store
        self.lookback_days = lookback_days
        self._memo: dict[str, pd.Series] = {}
        self._memo_end: date | None = None

    def ensure_lookback(self, days: int) -> None:
        """조회 창을 `days` 달력일 이상으로 늘린다 (줄이지는 않는다).

        창이 늘면 메모를 버린다 — 짧은 창으로 읽어 둔 시계열을 돌려주지 않게.
        `run_check` 가 포지션 진입일·DSL `lookback_days` 에 맞춰 부른다 (#43).

        Args:
            days: 필요한 달력일 수.
        """
        if days > self.lookback_days:
            self.lookback_days = days
            self._memo = {}
            self._memo_end = None

    def _query(self, tickers: list[str], end: date) -> pd.DataFrame:
        """없으면 빈 프레임 — 가격이 없는 것은 `check_position` 이 problems 로 적는다.

        Args:
            tickers: 읽을 티커들.
            end: 마지막 날짜. 시작일은 `end - lookback_days` 달력일.

        Returns:
            `ticker`·`date`·`close` 열 프레임. 스토어가 `StoreError` 를 내면 빈 프레임.
        """
        from msa.data.store import StoreError

        start = end - timedelta(days=self.lookback_days)
        try:
            df: pd.DataFrame = self.store.prices(
                tickers, start, end, min_rows=1, columns=["ticker", "date", "close"]
            )
        except StoreError:
            return pd.DataFrame(columns=["ticker", "date", "close"])
        return df

    @staticmethod
    def _series(df: pd.DataFrame, ticker: str) -> pd.Series:
        """`ticker`·`date`·`close` 프레임을 날짜 인덱스 종가 시계열로 바꾼다.

        Args:
            df: 한 티커의 가격 행.
            ticker: 시계열 이름으로 붙일 티커.

        Returns:
            날짜 오름차순 `float` 종가. `df` 가 비면 빈 Series.
        """
        if df.empty:
            return pd.Series(dtype=float)
        s: pd.Series = df.set_index(pd.to_datetime(df["date"]))["close"].astype(float)
        s = s.sort_index()
        s.name = ticker
        return s

    def prefetch(self, tickers: Iterable[str], end: date) -> None:
        """티커들을 한 질의로 읽어 메모에 둔다. 이전 메모는 버린다.

        가격이 없는 티커는 빈 Series 로 메모한다. 티커가 없으면 아무것도 하지 않는다.

        Args:
            tickers: 읽을 티커들 (대소문자 무관, 중복 허용).
            end: 마지막 날짜. 이후 같은 `end` 의 `closes` 만 메모를 쓴다.
        """
        want = sorted({t.upper() for t in tickers})
        if not want:
            return
        df = self._query(want, end)
        self._memo = {str(t): self._series(g, str(t)) for t, g in df.groupby("ticker", sort=False)}
        for t in want:
            self._memo.setdefault(t, pd.Series(dtype=float))
        self._memo_end = end

    def closes(self, ticker: str, end: date) -> pd.Series:
        """`end` 까지의 종가. 같은 `end` 로 선적재된 티커면 메모를, 아니면 새로 읽는다.

        Args:
            ticker: 티커 (대소문자 무관).
            end: 마지막 날짜 (포함).

        Returns:
            종가 시계열. 가격이 없으면 빈 Series.
        """
        t = ticker.upper()
        if end == self._memo_end and t in self._memo:
            return self._memo[t]
        return self._series(self._query([t], end), t)


# ---------------------------------------------------------------------------
# 조건 평가
# ---------------------------------------------------------------------------


@dataclass
class ConditionStatus:
    """트리거·무효화 조건 하나의 이번 점검 판정.

    Attributes:
        kind: `trigger` 또는 `invalidation`.
        observable: 조건 문구 (저널과 맞추는 키).
        source: 조건의 출처.
        action: 무효화 시 규정 조치. 트리거면 None.
        prior: 이전 상태 (최근 점검 저널, 없으면 thesis 스냅샷).
        status: 이번 판정 (`pending`·`met`·`missed`·`fired`·`manual`).
        machine: 기계가 판정했으면 True.
        detail: 판정 설명.
    """

    kind: str  # trigger | invalidation
    observable: str
    source: str
    action: str | None  # invalidation 만
    prior: str  # 이전 상태 (저널/스냅샷)
    status: str  # pending | met | missed | fired | manual
    machine: bool
    detail: str = ""

    @property
    def changed(self) -> bool:
        """기계가 이번에 이전 상태와 다르게 판정했으면 True (`manual` 은 변화가 아니다)."""
        return self.machine and self.status != self.prior and self.status != "manual"


def _eval_check(check: dict[str, Any], prices: PriceSource, asof: date) -> tuple[bool | None, str]:
    """DSL 평가 → (충족 여부 | None=평가 불가, 설명).

    `price_below`·`price_above` 는 최근 `days` 거래일 종가가 모두 `level` 미만/초과인지,
    `drawdown_from_high` 는 최근 `lookback_days` 고점 대비 하락이 `pct` 이상인지 본다.

    Args:
        check: 가격 DSL dict (`kind`, `ticker`, `level`/`days` 또는 `pct`/`lookback_days`).
        prices: 가격 소스.
        asof: 기준일. 이날까지의 종가만 본다.

    Returns:
        `(충족 여부, 설명)`. `manual`, 가격 없음, 이력 부족, 알 수 없는 `kind` 면 충족 여부가
        None.
    """
    kind = str(check.get("kind", "manual"))
    if kind == "manual":
        return None, "manual"
    ticker = str(check.get("ticker", ""))
    s = prices.closes(ticker, asof)
    if s.empty:
        return None, f"{ticker} 가격 없음 — 평가 불가"
    if kind in ("price_below", "price_above"):
        level = float(check["level"])
        days = int(check.get("days", 1))
        tail = s.tail(days)
        if len(tail) < days:
            return None, f"{ticker} 이력 {len(tail)}일 < {days}일 — 평가 불가"
        ok = bool((tail < level).all()) if kind == "price_below" else bool((tail > level).all())
        op = "<" if kind == "price_below" else ">"
        return (
            ok,
            f"{ticker} 최근 {days}일 종가 {op} {level}: {'충족' if ok else '미충족'} "
            f"(최종 {tail.iloc[-1]:.2f})",
        )
    if kind == "drawdown_from_high":
        pct = float(check["pct"])
        lb = int(check.get("lookback_days", 252))
        w = s.tail(lb)
        if len(w) < lb:  # 짧은 창의 고점은 선언한 "lb일 고점" 이 아니다 (#43, `CLAUDE.md` §2)
            return None, f"{ticker} 이력 {len(w)}일 < {lb}일 — 평가 불가"
        hi = float(w.max())
        dd = float(w.iloc[-1]) / hi - 1.0 if hi > 0 else 0.0
        ok = dd <= -pct
        return (
            ok,
            f"{ticker} {lb}일 고점 대비 {dd:+.1%} (기준 −{pct:.0%}): {'충족' if ok else '미충족'}",
        )
    return None, f"알 수 없는 check.kind={kind!r} — manual 로 취급"


PriorStatuses = dict[tuple[str, str], str]


def _entry_date(entry: Mapping[str, Any]) -> date | None:
    """저널 항목의 `date`. 없거나 읽을 수 없으면 None."""
    try:
        return date.fromisoformat(str(entry.get("date")))
    except ValueError:
        return None


def prior_statuses_by_theme(
    jdir: Path, opened: Mapping[str, date] | None = None
) -> dict[str, PriorStatuses]:
    """테마별 **가장 최근** 점검 저널 항목의 after 값. theme → {(kind, observable): status}.

    저널은 한 번만 읽는다 (`load_entries` 는 날짜 순이므로 마지막 항목이 최근이다).

    Args:
        jdir: 저널 디렉터리.
        opened: 테마 → 지금 포지션의 진입일. 그 전의 점검 항목은 읽지 않는다.

    Returns:
        테마 → {(`trigger`·`invalidation`, observable): after 상태}. 점검 항목이 없는 테마는
        키가 없다.
    """
    last: dict[str, dict[str, Any]] = {}
    for e in load_entries(jdir, "check"):
        theme = str(e.get("theme"))
        since = (opened or {}).get(theme)
        when = _entry_date(e)
        if since is not None and when is not None and when < since:
            continue  # 청산된 옛 포지션의 점검이다 — 확정 상태는 되돌아가지 않아 새 포지션을 막는다
        last[theme] = e
    out: dict[str, PriorStatuses] = {}
    for theme, e in last.items():
        prior: PriorStatuses = {}
        for kind, key in (("trigger", "trigger_status"), ("invalidation", "invalidation_status")):
            for x in e.get(key) or []:
                prior[(kind, str(x.get("observable")))] = str(x.get("after"))
        out[theme] = prior
    return out


def _last_close_date(ticker: str, prices: PriceSource, asof: date) -> date | None:
    """`asof` 까지의 마지막 종가 날짜. 가격이 없으면 None."""
    s = prices.closes(ticker, asof)
    return None if s.empty else pd.Timestamp(s.index[-1]).date()


def _stale_condition_tickers(
    thesis: dict[str, Any], own: str, prices: PriceSource, asof: date
) -> list[str]:
    """가격 조건이 보는 종목 중 최종 종가가 `PRICE_STALE_DAYS` 넘게 묵은 것의 설명.

    Args:
        thesis: thesis 스냅샷 dict.
        own: 포지션 자신의 종목 — `check_position` 이 따로 적으므로 뺀다.
        prices: 가격 소스.
        asof: 기준일.
    """
    checks = [x.get("check") for k in ("triggers", "invalidations") for x in thesis.get(k) or []]
    tickers = {str(c["ticker"]) for c in checks if isinstance(c, dict) and c.get("ticker")}
    out = []
    for t in sorted(tickers - {own}):
        last = _last_close_date(t, prices, asof)
        if last is not None and (asof - last).days > PRICE_STALE_DAYS:
            out.append(
                f"{t}: 최종 종가가 {last} 이다 — 기준일 {asof} 보다 {(asof - last).days}일 앞. "
                f"이 종목의 트리거·무효화 판정은 {last} 종가 기준이다"
            )
    return out


def _judge(
    kind: str, item: dict[str, Any], prior: str, prices: PriceSource, asof: date, fired_word: str
) -> tuple[str, bool, str]:
    """(status, machine, detail). 확정 → 유지 · DSL 없음/평가 불가 → manual · 아니면 기계 판정.

    트리거가 미충족이고 `by` 가 ISO 날짜이며 기준일 전이면 `missed` 로 본다. 다만 가격이 기한까지
    닿지 않으면 `pending` 으로 둔다.

    Args:
        kind: `trigger` 또는 `invalidation`.
        item: thesis 의 조건 항목 dict (`check`, `by` 등).
        prior: 이전 상태. `met`·`missed`·`fired` 면 그대로 유지한다.
        prices: 가격 소스.
        asof: 기준일.
        fired_word: 충족 시 쓸 상태 (`met` 또는 `fired`).

    Returns:
        `(상태, 기계 판정 여부, 설명)`.
    """
    if prior in ("met", "missed", "fired"):
        # 이미 확정된 상태는 되돌리지 않는다 (사람이 저널에 적은 판정)
        return prior, False, "확정 상태 유지"
    check = item.get("check")
    if not isinstance(check, dict) or check.get("kind", "manual") == "manual":
        return "manual", False, "기계 판정 불가 — 사람이 본다"
    try:
        ok, detail = _eval_check(check, prices, asof)
    except (KeyError, TypeError, ValueError) as e:
        # 조건 하나의 오타(`level: "$70"`)가 다른 포지션의 알림까지 지우면 안 된다
        return "manual", False, f"가격 조건을 읽을 수 없다 ({type(e).__name__}: {e}) — 사람이 본다"
    if ok is None:
        return "manual", False, detail
    status = fired_word if ok else "pending"
    if kind == "trigger" and not ok and item.get("by"):
        # 기한 경과 + 미충족 → missed. `by` 는 "2026-Q4" 같은 자유 문자열이라
        # ISO 날짜일 때만 본다
        try:
            by = date.fromisoformat(str(item["by"]))
            last_px = _last_close_date(str(check.get("ticker", "")), prices, asof)
            if by < asof and last_px is not None and last_px < by:
                # `missed` 는 확정 상태라 되돌리지 않는다 — 기한까지의 가격을 못 본 채 굳히지 않는다
                detail += (
                    f" · 기한 {by} 까지의 가격이 없다(최종 {last_px}) — missed 로 확정하지 않는다"
                )
            elif by < asof:
                status = "missed"
        except ValueError:
            pass
    return status, True, detail


def evaluate_conditions(
    thesis: dict[str, Any],
    prior: PriorStatuses,
    prices: PriceSource,
    asof: date,
) -> list[ConditionStatus]:
    """thesis 의 트리거·무효화를 하나씩 판정한다.

    이전 상태는 `prior` 에서, 없으면 항목의 `status`(기본 `pending`)에서 온다.

    Args:
        thesis: thesis 스냅샷 dict (`triggers`, `invalidations`).
        prior: 최근 점검 저널의 상태 (`prior_statuses_by_theme` 의 한 테마 값).
        prices: 가격 소스.
        asof: 기준일.

    Returns:
        트리거 먼저, 무효화 다음 순서의 조건 판정 목록.
    """
    out: list[ConditionStatus] = []
    for kind, key, fired_word in (
        ("trigger", "triggers", "met"),
        ("invalidation", "invalidations", "fired"),
    ):
        for item in thesis.get(key) or []:
            obs = str(item.get("observable"))
            p = prior.get((kind, obs), str(item.get("status", "pending")))
            status, machine, detail = _judge(kind, item, p, prices, asof, fired_word)
            out.append(
                ConditionStatus(
                    kind,
                    obs,
                    str(item.get("source", "")),
                    item.get("action"),
                    p,
                    status,
                    machine,
                    detail,
                )
            )
    return out


def dsl_tickers(thesis: dict[str, Any]) -> set[str]:
    """가격 DSL 이 참조하는 티커 — 가격 선적재용.

    Args:
        thesis: thesis 스냅샷 dict.

    Returns:
        트리거·무효화의 `check.ticker` 집합 (대문자).
    """
    out: set[str] = set()
    for key in ("triggers", "invalidations"):
        for item in thesis.get(key) or []:
            check = item.get("check")
            if isinstance(check, dict) and check.get("ticker"):
                out.add(str(check["ticker"]).upper())
    return out


def dsl_history_days(thesis: dict[str, Any]) -> int:
    """가격 DSL 이 요구하는 가장 긴 이력 (거래일) — 가격 창 크기용.

    `price_below`·`price_above` 는 `days`(기본 1), `drawdown_from_high` 는 `lookback_days`
    (기본 252)를 본다. 정수로 읽을 수 없는 값은 건너뛴다 — 평가(`_eval_check`)가 따로 다룬다.

    Args:
        thesis: thesis 스냅샷 dict.

    Returns:
        트리거·무효화 DSL 의 최대 요구 거래일. DSL 이 없으면 0.
    """
    need = 0
    for key in ("triggers", "invalidations"):
        for item in thesis.get(key) or []:
            check = item.get("check")
            if not isinstance(check, dict):
                continue
            kind = check.get("kind")
            if kind in ("price_below", "price_above"):
                raw = check.get("days", 1)
            elif kind == "drawdown_from_high":
                raw = check.get("lookback_days", 252)
            else:
                continue
            try:
                need = max(need, int(raw))
            except (TypeError, ValueError):
                continue
    return need


def _calendar_days(trading_days: int) -> int:
    """거래일 수를 그만큼 담을 달력일로 넉넉히 바꾼다.

    Args:
        trading_days: 필요한 거래일 수.

    Returns:
        `ceil(거래일 × 365/252) + _WINDOW_SLACK_DAYS`. 0 이하면 0.
    """
    if trading_days <= 0:
        return 0
    return math.ceil(trading_days * _CAL_PER_TRADING_DAY) + _WINDOW_SLACK_DAYS


def required_lookback_days(todo: Iterable[tuple[Position, dict[str, Any]]], asof: date) -> int:
    """점검할 포지션들이 요구하는 가격 창 (달력일).

    포지션마다 진입일부터(러너 트레일 고점), 러너 이동평균 창, 그 thesis 의 DSL 최대 이력 중
    가장 긴 것을 잡는다. 400일 고정 창에서는 오래된 포지션의 고점과 2년 `drawdown_from_high`
    가 잘렸다 (#43).

    Args:
        todo: (포지션, thesis 스냅샷) 목록.
        asof: 기준일.

    Returns:
        필요한 달력일 수. 포지션이 없으면 0.
    """
    need = 0
    for pos, thesis in todo:
        need = max(
            need,
            (asof - pos.opened_at).days,
            _calendar_days(pos.runner_ma_weeks * 5),
            _calendar_days(dsl_history_days(thesis)),
        )
    return need


# ---------------------------------------------------------------------------
# 포지션 점검
# ---------------------------------------------------------------------------


@dataclass
class LadderStatus:
    """사다리 한 단의 점검 결과.

    Attributes:
        step: 단 번호.
        filled: 이미 체결됐으면 True.
        trigger_price: 발동 가격.
        price_met: 종가가 발동 가격 이하이면 True (1단은 늘 False).
        thesis_met: 논지 조건(무효화 0건 · 트리거 ≥1, 3단은 2단 체결까지) 충족 여부.
        detail: 논지 조건 설명.
    """

    step: int
    filled: bool
    trigger_price: float
    price_met: bool
    thesis_met: bool
    detail: str

    @property
    def both(self) -> bool:
        """가격·논지 조건이 둘 다 충족됐고 아직 체결 전이면 True."""
        return self.price_met and self.thesis_met and not self.filled


@dataclass
class TpStatus:
    """익절 단계 하나의 점검 결과.

    Attributes:
        level: 단계 이름 (`tp1`·`tp2`·`runner`).
        filled: 이미 체결됐으면 True.
        machine: 기계가 판정했으면 True (가격 없는 조건은 False).
        met: 조건 충족 여부.
        detail: 판정 설명.
    """

    level: str
    filled: bool
    machine: bool
    met: bool
    detail: str


@dataclass
class PositionCheck:
    """포지션 하나의 점검 결과.

    Attributes:
        ticker: 종목 티커.
        theme: 테마 키.
        asof: 점검 기준일.
        close: 기준일까지의 마지막 종가. 가격이 없으면 None.
        entry_price: 1단 진입가.
        avg_price: 체결 평단. 체결이 없으면 None.
        move_from_entry: 초기가 대비 등락률. 가격이 없으면 None.
        move_from_avg: 평단 대비 등락률. 가격이나 평단이 없으면 None.
        conditions: 트리거·무효화 판정.
        triggers_met: 충족 트리거 수.
        triggers_total: 전체 트리거 수.
        invalidations_fired: 발동 무효화 수.
        manual_count: 사람이 봐야 하는 조건 수.
        ladder: 사다리 단별 결과 (단 번호 순).
        tier2_stop_price: 적용한 Tier-2 스탑가 (TP1 체결 후엔 평단 = 본전).
        tier2_basis: 스탑 근거.
        tier2_hit: 종가가 스탑가 이하이면 True.
        tier2_expected_from_avg: 체결 평단으로 다시 세운 유효 Tier-2 스탑 (대조용).
        time_stop_date: 시간 스탑일.
        days_to_time_stop: 시간 스탑일까지 남은 달력일 (음수면 경과).
        time_stop_warning: 30일 이내 예고 (충족 트리거 0건일 때만).
        time_stop_due: 시간 스탑 경과 (당일 포함, 충족 트리거 0건일 때만).
        tp: 익절 단계별 결과.
        alerts: 이 포지션에서 나온 알림.
        problems: 데이터·정합성 문제 문구.
        alerts_dropped: 문구 검사(`WordingViolation`)에 걸려 내보내지 못한 알림의 사유.
            `run_check` 가 리포트 수준 문제로 올린다.
    """

    ticker: str
    theme: str
    asof: date
    close: float | None
    entry_price: float
    avg_price: float | None
    move_from_entry: float | None
    move_from_avg: float | None
    conditions: list[ConditionStatus]
    triggers_met: int
    triggers_total: int
    invalidations_fired: int
    manual_count: int
    ladder: list[LadderStatus]
    tier2_stop_price: float
    tier2_basis: str
    tier2_hit: bool
    tier2_expected_from_avg: float | None  # 평단 −35% 계산값 (대조용)
    time_stop_date: date
    days_to_time_stop: int
    time_stop_warning: bool
    time_stop_due: bool
    tp: list[TpStatus]
    alerts: list[Alert] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    alerts_dropped: list[str] = field(default_factory=list)


def _sma(s: pd.Series, n: int) -> float | None:
    """마지막 `n` 개 값의 단순 평균.

    Args:
        s: 시계열.
        n: 창 길이 (관측 수).

    Returns:
        평균. 관측이 `n` 개 미만이면 None.
    """
    if len(s) < n:
        return None
    return float(s.tail(n).mean())


def check_position(
    pos: Position,
    thesis: dict[str, Any],
    prior: PriorStatuses,
    prices: PriceSource,
    asof: date,
) -> PositionCheck:
    """포지션 하나의 조건 · 사다리 · Tier-2 · 시간 스탑 · TP 를 점검하고 알림을 만든다.

    가격이 없거나 마지막 종가가 기준일보다 `PRICE_STALE_DAYS` 넘게 앞이면 `problems` 에
    적는다 (판정은 그 종가로 한다). 기록된 Tier-2 스탑이 체결 평단으로 다시 세운 값과
    1% 넘게 다르면 역시 `problems` 에 적는다. 주문은 내지 않는다.

    Args:
        pos: 열린 포지션.
        thesis: 그 포지션의 thesis 스냅샷 dict.
        prior: 그 테마의 이전 조건 상태.
        prices: 가격 소스.
        asof: 기준일.

    Returns:
        `PositionCheck` (알림 포함).
    """
    s = prices.closes(pos.ticker, asof)
    close = float(s.iloc[-1]) if not s.empty else None
    problems: list[str] = []
    if close is None:
        problems.append(f"{pos.ticker}: {asof} 까지의 가격이 없다 — 가격 기반 판정 전부 불가")
    else:
        # 스토어가 멈추면(2026-09-10) 마지막 종가가 기준일보다 한참 앞이다. 판정은 그 가격으로
        # 하되 몇 일자 가격인지 숨기지 않는다 (AUDIT_MASTER H2, `CLAUDE.md` §2).
        last_px = pd.Timestamp(s.index[-1]).date()
        if (asof - last_px).days > PRICE_STALE_DAYS:
            problems.append(
                f"{pos.ticker}: 최종 종가가 {last_px} 이다 — 기준일 {asof} 보다 "
                f"{(asof - last_px).days}일 앞. 스탑·사다리·TP 판정은 {last_px} 종가 기준이다"
            )
    problems += _stale_condition_tickers(thesis, pos.ticker, prices, asof)
    conds = evaluate_conditions(thesis, prior, prices, asof)
    trig = [c for c in conds if c.kind == "trigger"]
    inv = [c for c in conds if c.kind == "invalidation"]
    t_met = sum(1 for c in trig if c.status == "met")
    i_fired = sum(1 for c in inv if c.status == "fired")
    manual = sum(1 for c in conds if c.status == "manual")

    avg = pos.avg_price
    mv_entry = None if close is None else close / pos.entry_price - 1.0
    mv_avg = None if (close is None or avg is None) else close / avg - 1.0

    # 사다리
    ladder: list[LadderStatus] = []
    step2_filled = any(st.step == 2 and st.filled for st in pos.ladder)
    for st in sorted(pos.ladder, key=lambda x: x.step):
        tp_price = (
            st.trigger_price
            if st.trigger_price is not None
            else pos.entry_price * (1 - st.trigger_pct)
        )
        price_met = close is not None and st.step > 1 and close <= tp_price
        if st.step == 2:
            thesis_met = i_fired == 0 and t_met >= 1
            why = f"무효화 {i_fired}건 · 트리거 {t_met}/{len(trig)}"
        elif st.step == 3:
            thesis_met = i_fired == 0 and t_met >= 1 and step2_filled
            why = f"무효화 {i_fired}건 · 트리거 {t_met}/{len(trig)} · 2단 체결 {step2_filled}"
        else:
            thesis_met = True
            why = "1단 (진입)"
        ladder.append(LadderStatus(st.step, st.filled, float(tp_price), price_met, thesis_met, why))

    # Tier-2
    basis = pos.tier2_basis
    stop = pos.tier2_stop_price
    if pos.tp1_filled and avg is not None:
        basis, stop = "breakeven", avg  # 07 §5 전환 규칙
    # `docs/07` §4 는 Tier-2 를 "평단 −35%, 또는 포지션 손실이 총자본의 8% — 둘 중 먼저 오는 쪽"
    # 으로 선언했다. 평단 −35% 한 쪽만 대조하면 자본 규칙이 이긴 행에서 **사람을 오지목한다.**
    # L5 와 같은 함수(`ladders.tier2_rules`) 로 유효 스탑을 다시 세워 대조한다.
    expected = None
    exp_rule = None
    if avg is not None:
        filled_w = sum(s.weight for s in pos.ladder if s.filled) * pos.target_weight
        rules = tier2_rules(avg, filled_w)
        expected, exp_rule = rules.effective, rules.rule
    if (
        expected is not None
        and basis in ("avg_minus_35", "capital_8pct")
        and abs(stop / expected - 1) > 0.01
    ):
        problems.append(
            f"{pos.ticker}: tier2_stop_price {stop:.2f} 가 유효 Tier-2 계산값 {expected:.2f} "
            f"({exp_rule}, 체결 평단 기준) 와 1% 이상 다르다 — positions.yaml 갱신 누락인지 확인"
        )
    tier2_hit = close is not None and close <= stop

    # 시간 스탑
    days_left = (pos.time_stop_date - asof).days
    # **당일(`days_left == 0`)은 경과다.** `time_stop_date` 는 기한이고 `docs/07` §4 는
    # "horizon_months 상한 경과" 라고 적는다 — 그날은 상한에 닿은 날이다. 예전에는 예고로
    # 분류돼 리포트가 `D+0 예고` 라고 적었다 (2026-08-26 코드 리뷰). 알림 발생 자체는
    # 양쪽 다 같았고 문구만 달랐다.
    ts_warn = 0 < days_left <= TIME_STOP_WARN_DAYS and t_met == 0
    ts_due = days_left <= 0 and t_met == 0

    # TP
    tps: list[TpStatus] = []
    tp2_filled = any(t.level == "tp2" and t.filled for t in pos.tp)
    for t in pos.tp:
        if t.level == "runner":
            if not tp2_filled:
                tps.append(
                    TpStatus(t.level, t.filled, True, False, "TP2 체결 전 — 러너 트레일 비활성")
                )
                continue
            # 고점은 진입일부터다. 이력이 진입일까지 닿지 않으면 (주말·연휴 여유
            # `PRICE_STALE_DAYS` 밖) 고점이 잘린 것이니 계산하지 않는다 (#43, `CLAUDE.md` §2)
            if s.empty:  # 가격 없음은 위에서 이미 문제로 적었다
                tps.append(TpStatus(t.level, t.filled, False, False, "가격 없음 — 평가 불가"))
                continue
            first = pd.Timestamp(s.index[0]).date()
            if (first - pos.opened_at).days > PRICE_STALE_DAYS:
                why = f"종가 이력이 {first} 부터 — 진입일 {pos.opened_at} 이후 고점을 알 수 없다"
                problems.append(f"{pos.ticker}: 러너 트레일 평가 불가 — {why}")
                tps.append(TpStatus(t.level, t.filled, False, False, f"평가 불가 — {why}"))
                continue
            since = s.loc[pd.Timestamp(pos.opened_at) :]
            peak = float(since.max()) if not since.empty else None
            ma_n = pos.runner_ma_weeks * 5
            ma = _sma(s, ma_n)
            if ma is None:
                problems.append(
                    f"{pos.ticker}: 러너 {pos.runner_ma_weeks}주선 — 이력 {len(s)}일 < {ma_n}일, "
                    "이동평균 이탈은 평가 불가 (트레일만 판정)"
                )
            trail_hit = (
                close is not None
                and peak is not None
                and close <= peak * (1 - pos.runner_trail_pct)
            )
            ma_hit = close is not None and ma is not None and close < ma
            dd = None if (close is None or not peak) else close / peak - 1
            det = (
                f"고점 {peak if peak is None else round(peak, 2)} 대비 {pct(dd)} "
                f"(기준 −{pos.runner_trail_pct:.0%}) · "
                f"{pos.runner_ma_weeks}주선 {ma if ma is None else round(ma, 2)}"
            )
            tps.append(TpStatus(t.level, t.filled, True, bool(trail_hit or ma_hit), det))
        elif t.price is not None:
            met = close is not None and close >= t.price
            tps.append(
                TpStatus(
                    t.level, t.filled, True, met, f"종가 {close} vs {t.price:.2f} — {t.condition}"
                )
            )
        else:
            tps.append(TpStatus(t.level, t.filled, False, False, f"manual — {t.condition}"))

    pc = PositionCheck(
        ticker=pos.ticker,
        theme=pos.theme,
        asof=asof,
        close=close,
        entry_price=pos.entry_price,
        avg_price=avg,
        move_from_entry=mv_entry,
        move_from_avg=mv_avg,
        conditions=conds,
        triggers_met=t_met,
        triggers_total=len(trig),
        invalidations_fired=i_fired,
        manual_count=manual,
        ladder=ladder,
        tier2_stop_price=stop,
        tier2_basis=basis,
        tier2_hit=tier2_hit,
        tier2_expected_from_avg=expected,
        time_stop_date=pos.time_stop_date,
        days_to_time_stop=days_left,
        time_stop_warning=ts_warn,
        time_stop_due=ts_due,
        tp=tps,
        problems=problems,
    )
    pc.alerts = _alerts_for(pc)
    return pc


def _alerts_for(pc: PositionCheck) -> list[Alert]:
    """점검 결과에서 알림을 만든다 (문구까지 채운다).

    무효화 발동, 가격·논지 둘 다 충족된 미체결 사다리 단, 시간 스탑 예고·경과, 충족된
    미체결 TP, Tier-2 스탑 도달마다 하나씩.

    문구 검사(`format_alert`)에 걸린 알림은 **그 알림만** 빼고 사유를 `pc.alerts_dropped` 에
    적는다. 예전에는 예외가 `run_check` 까지 올라가 같은 날의 무효화·Tier-2 알림과
    `alerts.json` 까지 사라졌다 (#42, `CLAUDE.md` §2).

    Args:
        pc: 포지션 점검 결과. `alerts_dropped` 를 제자리에서 채운다.

    Returns:
        문구 검사를 통과한 알림 목록.
    """
    out: list[Alert] = []

    def mk(kind: AlertKind, **facts: Any) -> None:
        a = Alert(kind, pc.asof, pc.theme, pc.ticker, facts)
        try:
            a.text = format_alert(a)
        except WordingViolation as e:
            pc.alerts_dropped.append(f"{kind} 알림을 내보내지 않았다 — 문구 검사 위반: {e}")
            return
        out.append(a)

    for c in pc.conditions:
        if c.kind == "invalidation" and c.status == "fired" and (c.changed or c.prior != "fired"):
            mk(
                AlertKind.INVALIDATION_FIRED,
                observable=c.observable,
                source=c.source,
                action=c.action,
                detail=c.detail,
            )
    for ls in pc.ladder:
        if ls.both:
            mk(
                AlertKind.LADDER_STEP_MET,
                step=ls.step,
                move_from_entry=pc.move_from_entry,
                trigger_pct_neg=ls.trigger_price / pc.entry_price - 1.0,
                close=pc.close,
                invalidations_fired=pc.invalidations_fired,
                triggers_met=pc.triggers_met,
                triggers_total=pc.triggers_total,
            )
    if pc.time_stop_warning or pc.time_stop_due:
        mk(
            AlertKind.TIME_STOP_WARNING,
            days_left=pc.days_to_time_stop,
            time_stop_date=pc.time_stop_date.isoformat(),
            triggers_met=pc.triggers_met,
            triggers_total=pc.triggers_total,
        )
    for t in pc.tp:
        if t.met and not t.filled:
            mk(AlertKind.TP_MET, level=t.level, condition=t.detail, detail=t.detail, close=pc.close)
    if pc.tier2_hit:
        mk(
            AlertKind.TIER2_STOP_HIT,
            close=pc.close,
            stop_price=round(pc.tier2_stop_price, 4),
            basis=pc.tier2_basis,
            move_from_avg=pc.move_from_avg,
            move_from_entry=pc.move_from_entry,
        )
    return out


# ---------------------------------------------------------------------------
# 전체 실행 + 산출물
# ---------------------------------------------------------------------------


@dataclass
class CheckReport:
    """`msa check` 한 번의 결과.

    Attributes:
        asof: 점검 기준일.
        mode: 케이던스 (`daily` · `weekly`).
        positions: 점검한 포지션별 결과.
        alerts: 모든 포지션의 알림.
        out_dir: 산출물 디렉터리. 파일을 쓰지 않았으면 None.
        problems: 점검하지 못한 포지션 등 실행 수준 문제.
        unchecked: 점검하지 않은 미체결 제안(`proposed`) 목록.
    """

    asof: date
    mode: str  # daily | weekly
    positions: list[PositionCheck]
    alerts: list[Alert]
    out_dir: Path | None
    problems: list[str]
    #: `status: proposed` 행 (L5 제안) — 점검 대상이 아니라서 목록만 적는다. 문제가 아니다
    #: (종료 코드에 영향 없음). 승격 절차는 `state/portfolio/<date>/positions-proposal.md`.
    unchecked: list[str] = field(default_factory=list)

    def render(self) -> str:
        """리포트 본문. 한 번 만들면 재사용한다 (`run_check` 가 쓰고 CLI 가 또 찍는다).

        Returns:
            `text` 와 같은 문자열.
        """
        return self.text

    @cached_property
    def text(self) -> str:
        """리포트 본문 (처음 읽을 때 한 번 그린다)."""
        L = [
            f"포지션 점검 · {self.asof} · {self.mode} · 포지션 {len(self.positions)}개 · "
            f"알림 {len(self.alerts)}건",
            "",
        ]
        if not self.positions:
            L.append("보유 포지션 없음 (state/positions.yaml)")
        if self.unchecked:
            L += [
                f"미체결 제안 {len(self.unchecked)}건 — 점검하지 않았다. 집행은 사람이 한다 "
                "(CLAUDE.md §8): " + ", ".join(self.unchecked),
                "  → 체결 후 positions-proposal.md 의 절차대로 status: open 으로 올린다",
                "",
            ]
        for p in self.positions:
            L += [
                "=" * 78,
                f"{p.ticker} ({p.theme})  종가 {p.close}  초기가 {p.entry_price:.2f} "
                f"({pct(p.move_from_entry)})  "
                f"평단 {'—' if p.avg_price is None else f'{p.avg_price:.2f}'} "
                f"({pct(p.move_from_avg)})",
                f"  트리거 {p.triggers_met}/{p.triggers_total} 충족 · "
                f"무효화 {p.invalidations_fired}건 발동 · manual {p.manual_count}건",
            ]
            for c in p.conditions:
                mark = " ◀ 변화" if c.changed else ""
                L.append(
                    f"    [{c.kind[:4]}] {c.status:<8} {'기계' if c.machine else '사람'}  "
                    f"{c.observable}  — {c.detail}{mark}"
                )
            L.append(
                f"  Tier-2 스탑 {p.tier2_stop_price:.2f} ({p.tier2_basis}) · "
                f"{'도달' if p.tier2_hit else '미도달'}"
            )
            for ls in p.ladder:
                L.append(
                    f"  사다리 {ls.step}단 {'체결' if ls.filled else '대기'}  "
                    f"기준가 {ls.trigger_price:.2f}  "
                    f"가격 {'충족' if ls.price_met else '미충족'} · "
                    f"논지 {'충족' if ls.thesis_met else '미충족'} ({ls.detail})"
                    f"{'  ◀ 둘 다 충족' if ls.both else ''}"
                )
            ts = "예고" if p.time_stop_warning else ("경과" if p.time_stop_due else "—")
            L.append(f"  시간 스탑 {p.time_stop_date} (D{p.days_to_time_stop:+d}) {ts}")
            for t in p.tp:
                L.append(
                    f"  {t.level.upper():<6} "
                    f"{'체결' if t.filled else ('충족' if t.met else '미충족')} "
                    f"{'기계' if t.machine else '사람'}  {t.detail}"
                )
            for pr in p.problems:
                L.append(f"  ! {pr}")
        if self.alerts:
            L += ["", "=" * 78, "알림"]
            for a in self.alerts:
                L += ["", a.text]
        if self.problems:
            L += ["", "문제"] + [f"  ! {x}" for x in self.problems]
        L += ["", "이 리포트는 측정값이다. 주문은 내지 않으며 집행은 사람이 한다 (CLAUDE.md §8)."]
        return "\n".join(L)


def _journal_draft(
    theme: str, checks: list[PositionCheck], asof: date, mode: str, report_path: str
) -> dict[str, Any]:
    """테마 단위 점검 저널 초안 — 사람이 확인해 `msa journal new --from` 으로 넣는다.

    같은 조건이 여러 포지션에 있으면 처음 것만 쓴다. `manual` 판정은 after 에 이전 상태를
    그대로 둔다.

    Args:
        theme: 테마 키.
        checks: 그 테마의 포지션 점검 결과.
        asof: 점검 기준일.
        mode: 케이던스.
        report_path: 리포트 경로 (가능하면 저장소 상대 경로).

    Returns:
        `type: check` 저널 레코드 dict.
    """
    seen: dict[tuple[str, str], ConditionStatus] = {}
    for pc in checks:
        for c in pc.conditions:
            seen.setdefault((c.kind, c.observable), c)

    def rows(kind: str) -> list[dict[str, str]]:
        # manual 은 기계가 판정하지 못한 것 — 이전 상태를 그대로 두고 사람이 고친다
        return [
            {
                "observable": c.observable,
                "before": c.prior,
                "after": (c.status if c.status != "manual" else c.prior),
            }
            for (k, _), c in seen.items()
            if k == kind
        ]

    return {
        "type": "check",
        "date": asof.isoformat(),
        "theme": theme,
        "cadence": mode,
        "check_report": report_path,
        "trigger_status": rows("trigger"),
        "invalidation_status": rows("invalidation"),
        "thesis": None,
        "notes": "기계 초안 — manual 항목은 사람이 판정해 after 를 고친 뒤 저장한다",
        "links": [],
    }


def run_check(
    *,
    asof: date,
    mode: str,
    prices: PriceSource,
    positions_path: Path,
    journal_dir: Path,
    repo_root: Path,
    out_root: Path | None,
    positions: PositionsFile | None = None,
) -> CheckReport:
    """열린 포지션 전부를 점검하고, `out_root` 가 있으면 산출물을 쓴다.

    thesis 스냅샷이 비었거나 파일이 없는 포지션은 점검하지 않고 `problems` 에 적는다.
    `proposed` 행은 `unchecked` 에 목록만 남긴다. 가격 소스에 `ensure_lookback` 이 있으면
    창을 포지션이 요구하는 만큼(`required_lookback_days`) 늘리고, `prefetch` 가 있으면
    포지션·DSL 티커를 한 번에 선적재한다. 문구 검사로 뺀 알림은 `problems` 에 적는다.
    쓰는 파일: `<out_root>/<asof>/report.txt` · `positions.json` · 테마별
    `journal-draft-<theme>-<daily|weekly>.yaml`. 알림 배달은 하지 않는다.

    Args:
        asof: 점검 기준일.
        mode: 케이던스 (`daily` · `weekly`).
        prices: 가격 소스.
        positions_path: `positions.yaml` 경로 (`positions` 를 주면 읽지 않는다).
        journal_dir: 저널 디렉터리 (이전 조건 상태를 읽는다).
        repo_root: thesis 스냅샷 상대 경로의 기준 디렉터리.
        out_root: 산출물 루트. None 이면 파일을 쓰지 않는다.
        positions: 이미 읽은 포지션 파일. None 이면 `positions_path` 에서 읽는다.

    Returns:
        `CheckReport`.

    Raises:
        StateFileError: `positions.yaml` 이 스키마를 어길 때.
    """
    pf = positions if positions is not None else load_positions(positions_path)
    problems: list[str] = []
    # 0) `proposed`(L5 미체결 제안) 는 점검하지 않는다 — 체결도 저널도 없다. 목록만 남긴다
    unchecked = [f"{pos.ticker} ({pos.theme})" for pos in pf.proposed_positions()]
    # 1) thesis 스냅샷 로드 — 없는 포지션은 점검하지 않고 문제로 적는다
    todo: list[tuple[Position, dict[str, Any]]] = []
    for pos in pf.open_positions():
        if not pos.thesis_snapshot:  # 스키마가 open 에는 요구한다 — 타입 좁히기용 방어
            problems.append(f"{pos.ticker}: thesis_snapshot 이 비어 있다 — 점검하지 않았다")
            continue
        snap = repo_root / pos.thesis_snapshot
        if not snap.exists():
            problems.append(
                f"{pos.ticker}: thesis 스냅샷 없음 {pos.thesis_snapshot} — "
                "이 포지션은 점검하지 않았다"
            )
            continue
        try:
            todo.append((pos, load_snapshot(snap)))
        except (RefusedInput, yaml.YAMLError, OSError) as e:
            problems.append(
                f"{pos.ticker}: thesis 스냅샷을 읽지 못했다 {pos.thesis_snapshot} "
                f"({type(e).__name__}) — 이 포지션은 점검하지 않았다"
            )
    # 2) 가격 창을 포지션에 맞춘다 (소스가 지원하면) — 진입일·러너 이동평균·DSL 최대 이력.
    #    고정 400일 창이 오래된 포지션의 고점과 긴 `drawdown_from_high` 를 잘랐다 (#43)
    ensure = getattr(prices, "ensure_lookback", None)
    if callable(ensure):
        ensure(required_lookback_days(todo, asof))
    # 3) 가격 선적재 (소스가 지원하면) — 포지션 티커 + DSL 티커를 한 질의로
    prefetch = getattr(prices, "prefetch", None)
    if callable(prefetch):
        prefetch(
            {pos.ticker for pos, _ in todo} | {t for _, th in todo for t in dsl_tickers(th)}, asof
        )
    # 4) 점검 — 저널의 이전 상태는 한 번만 읽는다
    opened: dict[str, date] = {}
    for pos, _ in todo:
        opened[pos.theme] = min(pos.opened_at, opened.get(pos.theme, pos.opened_at))
    prior_by_theme = prior_statuses_by_theme(journal_dir, opened)
    checks = [
        check_position(pos, thesis, prior_by_theme.get(pos.theme, {}), prices, asof)
        for pos, thesis in todo
    ]
    alerts = [a for pc in checks for a in pc.alerts]
    # 문구 위반으로 뺀 알림은 리포트 수준 문제다 — 종료 코드·"사람이 할 것" 에 닿게 (#42)
    # 가격이 없거나 묵어 판정하지 못한 포지션도 문제다 — 세지 않으면 "문제 0" · 종료 코드 0 이 된다
    problems += [f"{pc.ticker}: {m}" for pc in checks for m in pc.alerts_dropped]
    problems += [m for pc in checks for m in pc.problems]  # 종목 이름이 이미 들어 있다
    report = CheckReport(
        asof=asof,
        mode=mode,
        positions=checks,
        alerts=alerts,
        out_dir=None,
        problems=problems,
        unchecked=unchecked,
    )
    if out_root is not None:
        out_dir = out_root / asof.isoformat()
        report.out_dir = out_dir
        rel_report = (
            (out_dir / "report.txt").relative_to(repo_root).as_posix()
            if out_dir.is_relative_to(repo_root)
            else str(out_dir / "report.txt")
        )
        for theme in sorted({pc.theme for pc in checks}):
            draft = _journal_draft(
                theme, [pc for pc in checks if pc.theme == theme], asof, mode, rel_report
            )
            kept = _write_draft(out_dir / f"journal-draft-{theme}-{mode}.yaml", draft)
            if kept is not None:
                problems.append(kept)
        # 초안에서 나온 문제까지 리포트에 싣는다 — 그래서 마지막에 쓴다
        write_snapshot(
            out_dir,
            texts={"report.txt": report.render()},
            jsons={"positions.json": [to_plain(pc, drop=_DROP_ALERTS) for pc in checks]},
        )
    return report


_DRAFT_MARK = "# 기계 초안 "


def _write_draft(path: Path, draft: dict[str, Any]) -> str | None:
    """점검 초안을 쓴다. **사람이 고친 초안은 덮지 않는다.**

    첫 줄에 기계가 쓴 본문의 해시를 남긴다. 본문이 그 해시와 같으면 아무도 고치지 않은 것이라
    새 판정으로 바꾼다 — 낡은 초안을 두면 리포트와 다른 상태가 저널로 확정된다.

    Args:
        path: 초안 경로. 케이던스가 이름에 들어간다(월요일에는 주간과 일간이 같은 폴더에 쓴다).
        draft: 초안 내용.

    Returns:
        고친 초안을 그대로 두었는데 그 뒤 판정이 바뀌었으면 알릴 문장, 아니면 None.
    """
    text = yaml_text(draft)
    mark = _DRAFT_MARK + hashlib.sha256(text.encode()).hexdigest()[:16]
    if path.exists():
        head, _, body = path.read_text(encoding="utf-8").partition("\n")
        untouched = head == _DRAFT_MARK + hashlib.sha256(body.encode()).hexdigest()[:16]
        if not untouched:
            if head == mark:  # 고친 뒤로 기계 판정은 그대로다
                return None
            return f"{path.name}: 사람이 고친 초안이라 덮지 않았다 — 이번 판정은 리포트에만 있다"
    atomic_write_text(path, f"{mark}\n{text}")
    return None


#: `positions.json` 에는 알림 본문을 싣지 않는다 (`alerts.json` 이 따로 있다).
_DROP_ALERTS = frozenset({"alerts"})
