"""알림 — 종류 · 문구 규약 · 배달 (`docs/09-operations.md` §3).

문구 규약 (`fin-checkup` 승계): **측정값과 사실만 전달하고 투자 권유를 하지 않는다.**
"CCJ 사세요" 가 아니라 "CCJ 사다리 2단 조건 충족: 가격 −13.2%, 무효화 0건, 트리거 1/3 충족".
`FORBIDDEN_WORDING` 이 그 규약의 기계적 하한이고 `assert_wording_ok()` 가 모든 문구를 통과시킨다 —
테스트가 이를 강제한다. 문구 규약을 통과했다고 권유가 아닌 것은 아니지만, 통과 못 하면
확실히 권유다.

배달: 텔레그램은 `MSA_TELEGRAM_TOKEN` · `MSA_TELEGRAM_CHAT_ID` 가 **둘 다** 있을 때만 보낸다.
없으면 "not configured" 로 보고한다. 호출자가 발신을 끄면(`send=False` — `msa check --no-send`,
`msa run daily` 를 `--send` 없이) `suppressed` 다. 어느 경우든 `state/checks/<date>/alerts.json` 에
남는다 — 텔레그램은 배달 수단이고 기록은 파일이다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from msa.errors import RefusedInput
from msa.fmt import pct
from msa.io import atomic_write_text
from msa.io_schemas import AlertJson
from msa.status import DeliveryStatus
from msa.vendor.scheduler import RunTracker
from msa.vendor.telegram import TelegramConfig, TelegramNotifier, telegram_config


class AlertKind(StrEnum):
    """docs/09 §3 표의 6행 + Tier-2 자본 스탑 (docs/07 §4 — 점검이 평가하므로 알림도 필요하다)
    + 일간 후보 다이제스트 (docs/09 §1 일간 행 — 후보 목록의 요약이지 권유가 아니다)."""

    MONTHLY_REPORT = "monthly_report"  # 마크다운 리포트 생성 — 경로·요약 (월간)
    MONTHLY_SUMMARY = "monthly_summary"  # 상위 5테마 + 계획 변경분 (월간)
    INVALIDATION_FIRED = "invalidation_fired"  # 즉시
    LADDER_STEP_MET = "ladder_step_met"  # 가격 + 논지 조건 동시 충족 (일간)
    TIME_STOP_WARNING = "time_stop_warning"  # 30일 전 예고
    TP_MET = "tp_met"  # TP 조건 충족 (일간)
    TIER2_STOP_HIT = "tier2_stop_hit"  # 07 §4 자본 스탑 (09 §3 표 밖 — 추가)
    DAILY_DIGEST = "daily_digest"  # 일간 후보 다이제스트 요약 (msa run daily --send)


#: 6종 (09 §3) — 로드맵 체크박스가 세는 단위. TIER2 는 07 §4 에서 온 추가분이다.
SIX_KINDS: tuple[AlertKind, ...] = (
    AlertKind.MONTHLY_REPORT,
    AlertKind.MONTHLY_SUMMARY,
    AlertKind.INVALIDATION_FIRED,
    AlertKind.LADDER_STEP_MET,
    AlertKind.TIME_STOP_WARNING,
    AlertKind.TP_MET,
)

#: 권유 문구 — 하나라도 걸리면 보내지 않는다 (테스트가 모든 템플릿을 이 목록에 통과시킨다).
FORBIDDEN_WORDING: tuple[str, ...] = (
    r"사세요",
    r"파세요",
    r"사라[\s.!]|사라$",
    r"팔아라",
    r"매수\s*하(세요|십시오|라|자)",
    r"매도\s*하(세요|십시오|라|자)",
    r"매수\s*추천",
    r"매도\s*추천",
    r"추천",
    r"권유",
    r"권장",
    r"강력\s*매수",
    r"비중\s*확대\s*(하세요|권)",
    r"\bbuy\b",
    r"\bsell\b",
    r"should\s+(buy|sell|add)",
)
_FORBIDDEN = tuple(re.compile(p, re.I) for p in FORBIDDEN_WORDING)

FOOTER = "측정값과 사실의 전달이며 투자 조언이 아니다. 집행 여부는 사람이 정한다."


class WordingViolation(RefusedInput, ValueError):
    """알림 문구에 권유 표현이 들어 있다."""


def assert_wording_ok(text: str, *, passthrough: Sequence[str] = ()) -> None:
    """`passthrough` 는 **에이전트가 쓴 원문**(논지 주장·무효화 조건 등)이다 — 검사에서 뺀다.

    규약이 막는 것은 **이 저장소가 기계로 만들어 내보내는 권유 문구**다. L3 산출물이
    "업계 추천 관행" 같은 서술로 `추천` 을 담고 있다고 해서 알림 전체가 죽으면, 검사는
    사실 전달을 막는 쪽으로 일한다. 원문은 그대로 싣되 검사 대상에서만 제외한다 —
    조용히 지우지 않는다 (`CLAUDE.md` §2).

    Args:
        text: 검사할 알림 문구.
        passthrough: 검사 전에 `text` 에서 공백으로 바꿔 뺄 원문 조각들. 빈 조각은 무시한다.

    Raises:
        WordingViolation: 남은 문구가 `FORBIDDEN_WORDING` 의 패턴 하나라도 맞을 때
            (대소문자 무시).
    """
    scanned = text
    for s in passthrough:
        if s:
            scanned = scanned.replace(s, " ")
    hits = [p.pattern for p in _FORBIDDEN if p.search(scanned)]
    if hits:
        raise WordingViolation(f"권유 표현: {hits} — 문구: {text[:120]!r}")


@dataclass
class Alert:
    """알림 한 건 — 측정값(`facts`)과 그것으로 만든 문구(`text`).

    Attributes:
        kind: 알림 종류.
        date: 알림 기준일.
        theme: 테마 키.
        ticker: 종목 티커. 테마 단위 알림이면 None.
        facts: 종류별 템플릿이 읽는 측정값.
        text: 배달할 문구. 비어 있으면 `deliver` 가 `format_alert` 로 채운다.
    """

    kind: AlertKind
    date: date
    theme: str
    ticker: str | None
    facts: dict[str, Any] = field(default_factory=dict)
    text: str = ""  # format_alert 가 채운다

    def to_json(self) -> AlertJson:
        """`alerts.json` 에 쓸 dict.

        Returns:
            필드 dict. `kind` 는 문자열, `date` 는 ISO 문자열로 바꾼다.
        """
        # `asdict` 는 `facts` 를 깊은 복사한다(안의 데이터클래스는 dict 로) — 그 동작을 지킨다.
        facts: dict[str, Any] = asdict(self)["facts"]
        return {
            "kind": str(self.kind),
            "date": self.date.isoformat(),
            "theme": self.theme,
            "ticker": self.ticker,
            "facts": facts,
            "text": self.text,
        }


def agent_prose(a: Alert) -> list[str]:
    """알림 본문에 **그대로 실린 에이전트/사람 원문** — 문구 검사에서 빼는 조각들.

    기계가 쓴 템플릿과 통과시킨 원문을 가르는 유일한 지점이다. 여기 없는 것은 전부
    코드가 쓴 문구로 취급하고 `FORBIDDEN_WORDING` 을 그대로 들이댄다.

    일간 다이제스트는 테마별 `thesis`·`invalidation`, 무효화 발동은 `observable`·`source`·
    `detail`, TP 충족은 `condition`·`detail`(`positions.yaml` 에 사람이 쓴 TP 조건 문구를
    싣는다)을 원문으로 본다. 다른 종류는 원문이 없다. 무효화의 `action` 은 enum
    (`msa.thesis.INVALIDATION_ACTIONS`)이라 원문이 아니고, 모든 값이 검사를 통과하는지
    테스트가 지킨다.

    Args:
        a: 알림.

    Returns:
        비어 있지 않은 원문 조각 목록.
    """
    f = a.facts
    out: list[str] = []
    if a.kind is AlertKind.DAILY_DIGEST:
        for b in f.get("themes") or []:
            out += [str(b.get("thesis") or ""), str(b.get("invalidation") or "")]
    elif a.kind is AlertKind.INVALIDATION_FIRED:
        # `source` 도 논지에 적힌 원문이다. 검사하면 출처 문구의 낱말 하나 때문에 Tier-1 스탑
        # 알림이 빠지고 리포트 문제 목록에만 남았다 (#55)
        out += [
            str(f.get("observable") or ""),
            str(f.get("source") or ""),
            str(f.get("detail") or ""),
        ]
    elif a.kind is AlertKind.TP_MET:
        # `check.py` 가 `TpLevel.condition`(사람 문구)을 담아 넘긴다. 검사하면 사람이 조건에 쓴
        # 낱말 하나가 점검 전체를 멈췄다 (#42)
        out += [str(f.get("condition") or ""), str(f.get("detail") or "")]
    return [s for s in out if s]


def _esc(s: str) -> str:
    """텔레그램 HTML 파스 모드용으로 `&`·`<`·`>` 를 이스케이프한다.

    Args:
        s: 원문.

    Returns:
        이스케이프한 문자열.
    """
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_alert(a: Alert) -> str:
    """사실만. 종류별 템플릿은 측정값의 나열이다 — 동사가 없다.

    문구 끝에 `FOOTER` 를 붙이고, 돌려주기 전에 `assert_wording_ok` 로 검사한다
    (`agent_prose` 의 원문은 검사에서 뺀다).

    Args:
        a: 알림. `facts` 에서 종류별 키를 읽는다 (없는 키는 `None` 으로 찍힌다).

    Returns:
        머리줄 · 본문 · 꼬리말로 된 알림 문구.

    Raises:
        WordingViolation: 만든 문구에 권유 표현이 걸릴 때.
        ValueError: 알 수 없는 `kind` 일 때 (enum 이 막으므로 도달하지 않는다).
    """
    f = a.facts
    who = f"{a.ticker} ({a.theme})" if a.ticker else a.theme
    if a.kind is AlertKind.INVALIDATION_FIRED:
        head = f"[무효화 발동] {who}"
        body = (
            f"조건: {f.get('observable')}\n"
            f"출처: {f.get('source')} · 규정 조치: {f.get('action')} (07 §4 Tier-1)\n"
            f"관측: {f.get('detail', '')}"
        )
    elif a.kind is AlertKind.LADDER_STEP_MET:
        head = f"[사다리 {f.get('step')}단 조건 충족] {who}"
        body = (
            f"가격: 초기가 대비 {pct(f.get('move_from_entry'))} "
            f"(기준 {pct(f.get('trigger_pct_neg'))})"
            f" · 종가 {f.get('close')}\n"
            f"논지: 무효화 {f.get('invalidations_fired')}건 · "
            f"트리거 {f.get('triggers_met')}/{f.get('triggers_total')} 충족"
        )
    elif a.kind is AlertKind.TIME_STOP_WARNING:
        # 같은 종류가 예고(D+n)와 경과(D−n) 양쪽에서 뜬다 (`check.py` — `ts_warn` · `ts_due`).
        # 리포트는 "D{n:+d} 예고/경과" 로 나누는데 알림만 늘 "N일 전" 이라 "−12일 전" 이 됐다.
        dl = f.get("days_left")
        n_days = int(dl) if isinstance(dl, int | float) else None
        if n_days is None:
            when = "예고"
        elif n_days > 0:
            when = f"{n_days}일 전"
        else:
            when = f"{-n_days}일 경과"
        head = f"[시간 스탑 {when}] {who}"
        body = (
            f"시간 스탑일 {f.get('time_stop_date')} · 충족 트리거 {f.get('triggers_met')}/"
            f"{f.get('triggers_total')}\n"
            f"규정: horizon 상한 경과 AND 트리거 0건 → 전량 청산 (07 §4)"
        )
    elif a.kind is AlertKind.TP_MET:
        head = f"[TP 조건 충족 · {str(f.get('level', '')).upper()}] {who}"
        body = f"조건: {f.get('condition')}\n관측: {f.get('detail', '')} · 종가 {f.get('close')}"
    elif a.kind is AlertKind.TIER2_STOP_HIT:
        head = f"[Tier-2 자본 스탑 도달] {who}"
        body = (
            f"종가 {f.get('close')} ≤ 스탑 {f.get('stop_price')} ({f.get('basis')})\n"
            f"평단 대비 {pct(f.get('move_from_avg'))} · "
            f"초기가 대비 {pct(f.get('move_from_entry'))}\n"
            "규정: 전량 청산 (07 §4)"
        )
    elif a.kind is AlertKind.MONTHLY_REPORT:
        head = f"[월간 리포트] {f.get('asof')}"
        body = (
            f"경로: {f.get('path')}\n테마 {f.get('n_themes')}개 · 상위 {f.get('top_k')} 검토 대상"
        )
    elif a.kind is AlertKind.DAILY_DIGEST:
        head = f"[일간 후보 다이제스트] {f.get('asof')}"
        news = f.get("new_items") or []
        # 파일(digest.md)이 머리·꼬리에 두 번 적는 고지를 알림도 적는다 — 본문이 종합·S/T/M·
        # 스코어보드 순위를 나열하므로, 알림만 보는 사람이 그것을 선정 규칙으로 읽으면 안 된다
        L = [str(f.get("honesty") or ""), ""] if f.get("honesty") else []
        L += ["오늘 새로 올라온 것:"]
        L += [f"  - {x}" for x in news] if news else ["  (없음)"]
        omitted = int(f.get("omitted") or 0)
        if omitted:  # 조용한 절단 금지 — 자른 개수를 적는다 (CLAUDE.md §2)
            L.append(f"  … 외 {omitted}건 (전문: {f.get('path', 'state/daily/')})")
        blocks = f.get("themes") or []
        n_p = int(f.get("picks_per_theme") or 0)
        L.append("")
        note = str(f.get("penalty_note") or "")
        if note:  # 무엇을 껐는지 알림만 보는 사람도 알아야 한다 (CLAUDE.md §2)
            L.append(note)
            L.append("")
        trimmed = str(f.get("thesis_trimmed") or "")
        L.append(
            f"후보 테마 {len(blocks)}개 (테마당 종목 {n_p}개까지)"
            + (f" — {trimmed}" if trimmed else "")
            + ":"
        )
        for i, b in enumerate(blocks):
            L.append(f"  {i + 1}. {b['head']}")
            if b.get("thesis"):  # 논지 한 줄 — 없으면 "논지 없음" 이 그대로 들어온다
                L.append(f"     논지: {b['thesis']}")
            n_inv = int(b.get("n_invalidations") or 0)
            if b.get("invalidation"):
                L.append(
                    f"     무효화: {b['invalidation']}"
                    + (f" (외 {n_inv - 1}개)" if n_inv > 1 else "")
                )
            L += [f"     · {x}" for x in b.get("picks") or []] or ["     · (적격 종목 없음)"]
            n_e = int(b.get("n_eligible") or 0)
            if n_e > len(b.get("picks") or []):
                L.append(f"     ({n_e}개 적격 중 {len(b['picks'])}개 표시 — 나머지는 전문에)")
            n_x = int(b.get("n_excluded") or 0)
            if n_x:
                L.append(f"     (제외 {n_x}개 — 사유는 전문에)")
        t_om = int(f.get("themes_omitted") or 0)
        if t_om:
            L.append(f"  … 외 테마 {t_om}개 (전문: {f.get('path', 'state/daily/')})")
        dem = f.get("demoted") or []
        if dem:  # 스코어보드 상위가 말없이 빠지지 않게 (CLAUDE.md §2)
            who = ", ".join(
                f"{d['theme']}(스코어보드 {d['rank']}위)"
                if d.get("rank") is not None
                else str(d["theme"])
                for d in dem
            )
            L.append(f"  소표본이라 뒤로 밀려 상위 K 에서 빠진 테마 {len(dem)}개: {who}")
        legend = f.get("legend") or []
        if legend:
            L.append("")
            L.append("플래그 뜻:")
            L += [f"  - {x}" for x in legend]
        pc = f.get("check")
        if pc:
            L.append("")
            L.append(
                f"보유 점검: 포지션 {pc.get('positions')} · 알림 {pc.get('alerts')} · "
                f"문제 {len(pc.get('problems') or [])} · 미체결 제안 {pc.get('unchecked')}"
            )
            L += [f"  - {x}" for x in (pc.get("problems") or [])]
        L.append("")
        L.append(f"전문: {f.get('path', 'state/daily/')}")
        L.append(str(f.get("honesty") or "측정값·후보 목록이다 — L1 점수의 예측력은 약하다"))
        body = "\n".join(L)
    elif a.kind is AlertKind.MONTHLY_SUMMARY:
        head = f"[월간 요약] {f.get('asof')}"
        tops = f.get("top5") or []
        lines = [f"  {i + 1}. {t}" for i, t in enumerate(tops)]
        changes = f.get("plan_changes") or []
        body = "상위 5테마:\n" + "\n".join(lines)
        body += "\n계획 변경분:\n" + (
            "\n".join(f"  - {c}" for c in changes) if changes else "  (없음)"
        )
    else:  # pragma: no cover — enum 이 막는다
        raise ValueError(a.kind)
    text = f"{head}\n{body}\n— {FOOTER}"
    assert_wording_ok(text, passthrough=agent_prose(a))
    return text


class SyncNotifier(Protocol):
    """`deliver` 가 요구하는 배달 채널의 모양 — 한 묶음을 차례로 보내고 건별 성공 여부."""

    def send_many_sync(self, chat_id: str, texts: Sequence[str]) -> list[bool]:
        """`texts` 를 차례로 보내고 건별 성공 여부를 같은 순서로 돌려준다.

        Args:
            chat_id: 받을 채팅 ID.
            texts: 보낼 문구들.

        Returns:
            `texts` 와 같은 길이의 성공 여부 목록.
        """
        ...


@dataclass(frozen=True)
class DeliveryResult:
    """`deliver` 의 결과.

    Attributes:
        json_path: 쓴 `alerts.json` 경로.
        status: 배달 상태 (`sent`·`partial`·`failed`·`not_configured`·`suppressed`·
            `nothing_to_send` 등).
        sent: 전송에 성공한 건수.
        failed: 전송에 실패한 건수.
    """

    json_path: Path
    status: DeliveryStatus  # `msa.status.DeliveryStatus` — 문자열 비교(`== "sent"`)가 그대로 된다
    sent: int
    failed: int


def deliver(
    alerts: list[Alert],
    out_dir: Path,
    *,
    cfg: TelegramConfig | None = None,
    use_env: bool = True,
    notifier: SyncNotifier | None = None,
    send: bool = True,
) -> DeliveryResult:
    """항상 `alerts.json` 을 쓴다. 텔레그램은 설정이 둘 다 있을 때만 — 한 루프로 전부 보낸다.

    `send=False` 면 **어떤 채널로도 보내지 않는다** (`--no-send` · `--send` 없는 실행). 설정이
    있었는지 없었는지와 무관하므로 `not_configured` 가 아니라 `suppressed` 로 보고한다 — 안 보낸
    이유를 뭉개지 않는다 (`CLAUDE.md` §2). 파일(`alerts.json`)은 어느 경우든 쓴다.

    `text` 가 빈 알림은 `format_alert` 로 채운다 (`alerts` 의 항목을 제자리에서 바꾼다).
    텔레그램으로는 HTML 이스케이프한 문구를 보낸다.

    Args:
        alerts: 배달할 알림들.
        out_dir: `alerts.json` 을 쓸 디렉터리. 없으면 만든다.
        cfg: 텔레그램 설정. None 이고 `use_env` 면 환경변수에서 읽는다.
        use_env: `cfg` 가 None 일 때 환경변수를 볼지.
        notifier: 배달 채널. None 이면 `TelegramNotifier` 를 만든다 (테스트용 주입 지점).
        send: False 면 어떤 채널로도 보내지 않는다.

    Returns:
        파일 경로 · 배달 상태 · 성공/실패 건수.

    Raises:
        WordingViolation: 어떤 알림 문구에 권유 표현이 걸릴 때. `text` 가 빈 알림에서 걸리면
            `alerts.json` 을 쓰기 전에, 미리 채워진 문구에서 걸리면 쓴 뒤에 나간다.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    for a in alerts:
        if not a.text:
            a.text = format_alert(a)
    # **파일을 먼저 쓴다.** 문구 검사가 걸리면 예외가 나가는데, 그게 검사 뒤였을 때는
    # `alerts.json` 자체가 안 남아 "무엇이 걸렸는지" 를 볼 물건이 사라졌다 (docstring 위반).
    path = out_dir / "alerts.json"
    atomic_write_text(path, json.dumps([a.to_json() for a in alerts], ensure_ascii=False, indent=1))
    for a in alerts:
        assert_wording_ok(a.text, passthrough=agent_prose(a))
    if not alerts:
        return DeliveryResult(path, DeliveryStatus.NOTHING_TO_SEND, 0, 0)
    if not send:
        return DeliveryResult(path, DeliveryStatus.SUPPRESSED, 0, 0)
    if cfg is None and use_env:
        cfg = telegram_config()
    if cfg is None:
        return DeliveryResult(path, DeliveryStatus.NOT_CONFIGURED, 0, 0)
    n: SyncNotifier = notifier or TelegramNotifier(cfg.token)
    oks = n.send_many_sync(cfg.chat_id, [_esc(a.text) for a in alerts])
    sent = sum(1 for ok in oks if ok)
    failed = len(oks) - sent
    if failed == 0:
        status = DeliveryStatus.SENT
    else:
        status = DeliveryStatus.PARTIAL if sent else DeliveryStatus.FAILED
    return DeliveryResult(path, status, sent, failed)


#: 발신을 시도했는데 한 건이라도 못 보낸 상태 — 점검 폴링을 성공으로 기록하지 않는다.
#: `not_configured`·`suppressed`·`nothing_to_send` 는 의도한 미전송(기록은 `alerts.json`)이라
#: 여기 없다. 막으면 텔레그램을 쓰지 않는 운영에서 `last_run.json` 이 영영 멈춘다.
DELIVERY_SHORTFALL: frozenset[DeliveryStatus] = frozenset(
    {DeliveryStatus.FAILED, DeliveryStatus.PARTIAL}
)


def record_check_poll(tracker: RunTracker, res: DeliveryResult) -> str | None:
    """점검의 마지막 성공 시각을 **배달이 모자라지 않았을 때만** 기록한다.

    `msa check` 와 `run_cadence_check`(일간·주간 점검 단계)가 같은 규칙을 쓰도록 한 곳에 둔다.
    예전에는 두 자리 모두 `deliver` 결과와 무관하게 `mark_polled()` 를 불러, 텔레그램이 죽은
    날의 무효화 알림이 `alerts.json` 에만 남고 다음 실행의 조회 창(1일)이 그 구간을 건너뛰었다
    (`vendor/scheduler.py` 머리말 "성공했을 때만 기록한다", `CLAUDE.md` §2).

    Args:
        tracker: 점검 케이던스의 실행 기록기 (`state/checks/last_run.json`).
        res: 이번 점검 알림의 `deliver` 결과.

    Returns:
        기록했으면 None. 기록하지 않았으면 그 사실과 이유를 적은 문구 — 호출자가 리포트·
        stdout 에 싣는다.
    """
    if res.status in DELIVERY_SHORTFALL:
        return (
            f"알림 배달 {res.status} (전송 {res.sent} · 실패 {res.failed}) — 마지막 성공 점검 "
            f"시각(last_run.json)을 갱신하지 않았다. 다음 실행이 이 구간을 다시 본다. "
            f"보내지 못한 알림은 {res.json_path} 에 있다"
        )
    tracker.mark_polled()
    return None
