"""결정 저널 — `journal/` append-only (`CLAUDE.md` §6, `docs/09-operations.md` §2).

항목 6종: `entry` · `check` · `add` · `tp` · `exit` · `reject`. 각 항목은 dataclass 로 받아
**필수 필드가 비면 작성을 거부한다** (`IncompleteEntry`). 파일명은
`YYYY-MM-DD-<theme>-<type>.md` 이고, 이미 있으면 덮어쓰지 않는다 — 같은 날 같은 종류가 둘이면
`suffix` 를 준다. 진입·(재실행이 있는) 점검·기각 항목은 `.thesis.yaml` 스냅샷을 옆에 남긴다.

append-only 강제는 git 으로 한다: `verify_append_only()` 는 HEAD 에 들어 있는 `journal/` 파일이
작업트리·인덱스에서 바뀌었거나 지워졌으면 실패한다. `scripts/journal-precommit.sh` 가 커밋 직전에
같은 검사를 돌린다 (설치는 `msa journal install-hook` — 자동으로 깔지 않는다).

마크다운 항목의 머리에는 YAML front matter 가 있다. 캘리브레이션·기각 대장은 그 front matter 를
읽는다 — 사람이 읽는 본문과 기계가 읽는 필드를 한 파일에 두되, 기계는 본문을 파싱하지 않는다.
"""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal, get_args

import yaml

from msa.config import JOURNAL_DIRNAME, REPO_ROOT
from msa.dates import parse_date
from msa.errors import Immutable, RefusedInput
from msa.io import atomic_write_text, to_plain, yaml_text
from msa.ops.state_files import ROLES, TP_LEVELS
from msa.ops.thesis import ThesisInvalid, diff_thesis, render_diff, validate_thesis
from msa.thesis import (
    AXES,
    AXIS_VERDICTS,
    CONFIDENCE_PROVENANCE,
    REJECTION_PATHS,
    THESIS_SUFFIX,
    read_thesis_yaml,
)

BLOCKS = ("A", "B", "C", "D", "E", "F")
ENTRY_TYPES = ("entry", "check", "add", "tp", "exit", "reject")
# 열거형은 `Literal` 에 한 번 적고 런타임 검사는 `get_args` 로 같은 값을 본다 (역할·TP 단계는
# `state_files`, thesis 쪽 enum 은 `msa.thesis` 의 것을 쓴다).
ExitVia = Literal["tier1", "tier2", "time_stop", "tp_complete", "human"]
CheckCadence = Literal["weekly", "monthly", "daily"]
LadderStepNo = Literal[2, 3]
EXIT_VIAS: tuple[str, ...] = get_args(ExitVia)
CHECK_CADENCES: tuple[str, ...] = get_args(CheckCadence)
LADDER_STEPS: tuple[int, ...] = get_args(LadderStepNo)

log = logging.getLogger(__name__)

#: libyaml 이 있으면 C 로더 — 평문 로더와 결과가 같다 (템플릿·스냅샷·front matter 로 대조했다).
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _yaml_load(text: str) -> Any:
    """YAML 문자열을 안전 로더(가능하면 C 로더)로 읽는다.

    Args:
        text: YAML 문자열.

    Returns:
        파싱한 객체.
    """
    return yaml.load(text, Loader=_Loader)  # SafeLoader 계열만 고른다


class IncompleteEntry(RefusedInput, ValueError):
    """필수 필드가 비어 작성이 거부됐다. 어떤 필드인지 전부 나열한다."""


class JournalImmutable(Immutable, RuntimeError):
    """기존 파일을 덮어쓰려 했다 — 생각이 바뀌면 새 항목을 추가하고 링크한다."""


def journal_dir(root: Path | None = None) -> Path:
    """저널 디렉터리 경로.

    Args:
        root: 저장소 루트. None 이면 `REPO_ROOT`.

    Returns:
        `<root>/journal`.
    """
    return (root or REPO_ROOT) / JOURNAL_DIRNAME


# ---------------------------------------------------------------------------
# 항목 dataclass — 각자 validate() 가 누락 필드 목록을 돌려준다
# ---------------------------------------------------------------------------


def _blank(s: str | None) -> bool:
    """None 이거나 공백뿐이면 True.

    Args:
        s: 검사할 값.

    Returns:
        비었으면 True.
    """
    return s is None or not str(s).strip()


def _is_number(v: Any) -> bool:
    """실수인가 (bool 은 아니다). 기계 초안(`ops/ingest`)이 모르는 값을 null 로 두므로 여기서
    거른다.

    Args:
        v: 검사할 값.

    Returns:
        `int`·`float` 이고 `bool` 이 아니면 True.
    """
    return isinstance(v, int | float) and not isinstance(v, bool)


def _reject(label: str, missing: list[str]) -> None:
    """누락이 하나라도 있으면 전부 나열해 거부한다 — 한 번에 고치게.

    Args:
        label: 오류 문구의 항목 이름 (예 `진입`).
        missing: 누락·위반 설명 목록. 비면 아무것도 하지 않는다.

    Raises:
        IncompleteEntry: `missing` 이 비어 있지 않을 때.
    """
    if missing:
        raise IncompleteEntry(f"{label} 항목 작성 거부 — 누락:\n  - " + "\n  - ".join(missing))


def _axis_problems(verdicts: dict[str, str]) -> list[str]:
    """5축 전부 있고 각 판정이 enum 안인가 (진입·기각 공통).

    Args:
        verdicts: 축 이름 → 판정.

    Returns:
        문제 설명 목록 (문제가 없으면 빈 리스트).
    """
    if sorted(verdicts) != sorted(AXES) or any(v not in AXIS_VERDICTS for v in verdicts.values()):
        return [f"axis_verdicts 5축 {AXES} 각각 ∈ {AXIS_VERDICTS}"]
    return []


def _thesis_problems(thesis: dict[str, Any] | None) -> list[str]:
    """thesis 가 있으면 운영 최소 검증 — 위반 문구를 누락 목록에 그대로 싣는다.

    Args:
        thesis: thesis dict. None 이면 검증하지 않는다.

    Returns:
        위반 문구 목록 (`validate_thesis` 가 통과하거나 thesis 가 없으면 빈 리스트).
    """
    if thesis is None:
        return []
    try:
        validate_thesis(thesis)
    except ThesisInvalid as e:
        return [str(e)]
    return []


def _theme_tag(theme: str) -> str:
    """파일명용 테마 토큰 — 소문자·영숫자·`_`·`-` 외는 `_`.

    Args:
        theme: 테마 키.

    Returns:
        소문자로 바꾸고 허용 밖 문자를 `_` 로 바꾼 토큰.
    """
    return re.sub(r"[^a-z0-9_\-]", "_", theme.lower())


class _Record:
    """여섯 항목의 공통 면 — 파일명 태그 · front matter · 렌더/검증 인터페이스.

    각 dataclass 가 `type` 을 `init=False` 필드로 고정한다. 렌더는 항목마다 다르므로 여기서는 모양만
    정한다: `render(thesis_file=, diff_text=)` 는 쓰지 않는 인자를 무시한다.
    """

    type: str
    date: date
    theme: str
    links: list[str]

    @property
    def tag(self) -> str:
        """파일명의 종류 토큰 — 기본은 `type` (사다리는 `add2`, TP 는 `tp1` 처럼 덮어쓴다)."""
        return self.type

    def validate(self) -> None:
        """필수 필드를 검사한다. 하위 클래스가 구현한다.

        Raises:
            NotImplementedError: 하위 클래스가 구현하지 않았을 때.
        """
        raise NotImplementedError

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """마크다운 항목 본문을 만든다. 하위 클래스가 구현한다.

        Args:
            thesis_file: 옆에 남긴 thesis 스냅샷 경로. 쓰지 않는 항목은 무시한다.
            diff_text: thesis 재실행 diff. 쓰지 않는 항목은 무시한다.

        Returns:
            front matter 를 포함한 마크다운.

        Raises:
            NotImplementedError: 하위 클래스가 구현하지 않았을 때.
        """
        raise NotImplementedError

    def _front_matter(self, extra: dict[str, Any]) -> str:
        """레코드 필드(thesis 제외) + `extra` 를 YAML front matter 로 만든다.

        Args:
            extra: front matter 에 더할 필드 (같은 키는 덮어쓴다).

        Returns:
            `---` 로 감싼 YAML 문자열.
        """
        d = to_plain(self)
        d.pop("thesis", None)  # 스냅샷은 .thesis.yaml 로 — 본문에는 전문을 싣는다
        d.update(extra)
        return "---\n" + yaml_text(d) + "---\n"

    def _links(self) -> list[str]:
        """`## 관련 항목` 절의 줄들.

        Returns:
            링크가 있으면 제목과 목록 줄, 없으면 빈 리스트.
        """
        return ["", "## 관련 항목", *[f"- {x}" for x in self.links]] if self.links else []


def _notes(notes: str) -> list[str]:
    """`## 비고` 절의 줄들.

    Args:
        notes: 비고 본문.

    Returns:
        공백뿐이 아니면 제목과 본문 줄, 아니면 빈 리스트.
    """
    return ["", "## 비고", "", notes.strip()] if notes.strip() else []


@dataclass
class StockPlan:
    """매매계획서 한 줄 (docs/07 §6) — 진입 항목이 종목별로 담는 것.

    Attributes:
        ticker: 종목 티커.
        role: `anchor` 또는 `torque`.
        target_weight: 목표 비중.
        ladder_prices: 사다리 1·2·3단 가격.
        ladder_weights: 사다리 단별 목표비중 대비 배분.
        tier2_stop_price: Tier-2 스탑 가격.
        tier2_pct_from_entry: 초기가 대비 스탑 하락률 (음수).
        time_stop_date: 시간 스탑일.
        tp_conditions: TP1 · TP2 · 러너 조건 문구 3개.
        tp_prices: TP 단계별 가격 (가격 조건이 아니면 None).
    """

    ticker: str
    role: str  # anchor | torque
    target_weight: float
    ladder_prices: list[float]  # 1·2·3단 가격
    ladder_weights: list[float]  # 목표비중 대비 배분
    tier2_stop_price: float
    tier2_pct_from_entry: float  # 초기가 대비 (음수, 예 −0.405) — 사용자가 보는 숫자
    time_stop_date: date
    tp_conditions: list[str]  # TP1 · TP2 · 러너 조건 문구 3개
    tp_prices: list[float | None] = field(default_factory=lambda: [None, None, None])

    def problems(self) -> list[str]:
        """누락·위반 설명 목록 (티커, 역할, 사다리 3단, TP 문구 3개, 시간 스탑일, 음수 스탑률).

        Returns:
            문제 설명 목록. 문제가 없으면 빈 리스트.
        """
        p: list[str] = []
        if _blank(self.ticker):
            p.append("stocks[*].ticker")
        if self.role not in ROLES:
            p.append(f"stocks[{self.ticker}].role ∈ {{anchor, torque}}")
        if len(self.ladder_prices) != 3 or len(self.ladder_weights) != 3:
            p.append(f"stocks[{self.ticker}].ladder_prices/ladder_weights 는 3단이어야 한다")
        if len(self.tp_conditions) != 3 or any(_blank(c) for c in self.tp_conditions):
            p.append(f"stocks[{self.ticker}].tp_conditions 3단 (TP1·TP2·러너) 문구")
        if not isinstance(self.time_stop_date, date):
            p.append(f"stocks[{self.ticker}].time_stop_date")
        if self.tier2_pct_from_entry >= 0:
            p.append(f"stocks[{self.ticker}].tier2_pct_from_entry 는 음수(초기가 대비 하락률)")
        return p


@dataclass
class EntryRecord(_Record):
    """진입 항목 — docs/09 §2 "진입 항목이 담는 것" 을 하나라도 빼면 거부.

    Attributes:
        date: 진입일.
        theme: 테마 키.
        thesis: thesis 전문 (스냅샷으로 남긴다).
        confidence_provenance: 확신도 산출 주체 (`human` · `referee`).
        l1_blocks: L1 블록 A..F 점수 6개.
        axis_verdicts: 가치함정 5축 판정.
        stocks: 종목별 매매계획 (최소 1개).
        deviated_from_machine: 기계 권고와 다르게 결정했으면 True.
        deviation_reason: 이탈 이유. `deviated_from_machine` 이면 필수.
        bear_case: 약세 논거 원문. 비면 thesis 의 것을 쓴다.
        scan: 이 결정이 본 스코어보드 스냅샷 경로.
        links: 관련 저널 항목.
        notes: 비고.
        type: 항목 종류 (`entry` 고정).
    """

    date: date
    theme: str
    thesis: dict[str, Any]
    confidence_provenance: str  # human | referee — 누가 c 를 산출했는가
    l1_blocks: dict[str, float]  # A..F 블록 점수 6개
    axis_verdicts: dict[str, str]  # 5축 판정
    stocks: list[StockPlan]
    deviated_from_machine: bool
    deviation_reason: str = ""  # deviated_from_machine 이면 필수
    bear_case: str = ""  # 비면 thesis.bear_case 를 쓴다 — 그것도 비면 거부
    scan: str = ""  # state/scans/<date>/
    links: list[str] = field(default_factory=list)
    notes: str = ""
    type: str = field(default="entry", init=False)

    def validate(self) -> None:
        """진입 항목의 필수 필드를 검사한다.

        Raises:
            IncompleteEntry: thesis 위반, 산출 주체·L1 블록·5축 판정 오류, 종목 계획 누락,
                이탈 이유·bear_case·scan 누락 중 하나라도 있을 때 (전부 나열한다).
        """
        missing = _thesis_problems(self.thesis)
        if self.confidence_provenance not in CONFIDENCE_PROVENANCE:
            missing.append(f"confidence_provenance ∈ {CONFIDENCE_PROVENANCE} (누가 c 를 산출했나)")
        if sorted(self.l1_blocks) != list(BLOCKS):
            missing.append(f"l1_blocks 는 {BLOCKS} 6개 값 (있는 것: {sorted(self.l1_blocks)})")
        elif any(not _is_number(v) for v in self.l1_blocks.values()):
            missing.append("l1_blocks 값은 실수 — 스코어보드(scoreboard.csv) A..F 에서 채운다")
        missing += _axis_problems(self.axis_verdicts)
        if not self.stocks:
            missing.append("stocks (종목·비중·사다리·스탑·TP) 최소 1개")
        for s in self.stocks:
            missing.extend(s.problems())
        if self.deviated_from_machine and _blank(self.deviation_reason):
            missing.append("deviation_reason — 기계 권고와 다르게 결정했다면 그 이유")
        if _blank(self.bear_case) and _blank(self.thesis.get("bear_case")):
            missing.append("bear_case 원문")
        if _blank(self.scan):
            missing.append("scan — 이 결정이 본 스코어보드 스냅샷 경로")
        _reject("진입", missing)

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """진입 항목 마크다운 — 논지 전문, bear_case, 블록·5축 표, 매매계획, 이탈 이유.

        Args:
            thesis_file: thesis 스냅샷 경로 (front matter 와 본문에 적는다).
            diff_text: 쓰지 않는다.

        Returns:
            front matter 를 포함한 마크다운.
        """
        t = self.thesis
        bear = self.bear_case or t.get("bear_case", "")
        snap = thesis_file or ""
        fm = self._front_matter(
            {
                "cycle_confidence": t.get("cycle_confidence"),
                "horizon_months": t.get("horizon_months"),
                "thesis_snapshot": snap,
            }
        )
        body = [
            f"# {self.theme} · 진입 · {self.date}",
            "",
            f"- thesis 스냅샷: `{snap}`",
            f"- 스코어보드 스냅샷: `{self.scan}`",
            f"- cycle_confidence: **{t.get('cycle_confidence')}** "
            f"(산출: {self.confidence_provenance})",
            f"- horizon_months: {t.get('horizon_months')}",
            "",
            "## 논지 (thesis 전문)",
            "",
            "```yaml",
            yaml_text(t).rstrip(),
            "```",
            "",
            "## bear_case 원문",
            "",
            bear.strip(),
            "",
            "## L1 블록 6개 · 가치함정 5축",
            "",
            "| " + " | ".join(BLOCKS) + " |",
            "|" + "---|" * 6,
            "| " + " | ".join(f"{self.l1_blocks[b]:.2f}" for b in BLOCKS) + " |",
            "",
            "| " + " | ".join(AXES) + " |",
            "|" + "---|" * 5,
            "| " + " | ".join(self.axis_verdicts[a] for a in AXES) + " |",
            "",
            "## 매매계획 (종목 · 비중 · 사다리 · 스탑 · TP)",
            "",
            *_stock_table(self.stocks),
            "",
            "## 기계 권고와 다르게 결정했다면 그 이유",
            "",
            (
                self.deviation_reason.strip()
                if self.deviated_from_machine
                else "이탈 없음 — 기계 권고대로"
            ),
            *_notes(self.notes),
            *self._links(),
            "",
            "> 측정값과 명시된 가정이다. 투자 조언이 아니며 집행은 사람이 한다.",
        ]
        return fm + "\n".join(body) + "\n"


@dataclass
class StatusChange:
    """트리거·무효화 하나의 상태 변화.

    Attributes:
        observable: 조건 문구.
        before: 이전 상태.
        after: 현재 상태. 변화가 없으면 `before` 와 같다.
    """

    observable: str
    before: str
    after: str

    def row(self) -> str:
        """마크다운 표 한 행. 상태가 바뀌었으면 `◀ 변화` 표시를 붙인다.

        Returns:
            `| observable | 이전 | 현재 |` 꼴 문자열.
        """
        mark = " ◀ 변화" if self.before != self.after else ""
        return f"| {self.observable} | {self.before} | {self.after}{mark} |"


def _status_table(title: str, rows: list[StatusChange]) -> list[str]:
    """상태 변화 표 절의 줄들.

    Args:
        title: 절 제목.
        rows: 상태 변화 행들.

    Returns:
        제목 · 표 머리 · 행 줄 목록.
    """
    return ["", f"## {title}", "", "| observable | 이전 | 현재 |", "|---|---|---|"] + [
        r.row() for r in rows
    ]


@dataclass
class CheckRecord(_Record):
    """점검 항목 — 트리거/무효화 상태 변화 + (재실행 시) thesis diff.

    Attributes:
        date: 점검일.
        theme: 테마 키.
        cadence: `weekly` · `monthly` · `daily`.
        trigger_status: 모든 트리거의 (이전 → 현재).
        invalidation_status: 모든 무효화의 (이전 → 현재).
        check_report: 점검 리포트 경로.
        thesis: 재실행된 thesis. 있으면 스냅샷과 diff 를 남긴다.
        notes: 비고.
        links: 관련 저널 항목.
        type: 항목 종류 (`check` 고정).
    """

    date: date
    theme: str
    cadence: str  # weekly | monthly | daily
    trigger_status: list[StatusChange]  # 모든 트리거의 (이전 → 현재). 변화 없으면 before == after
    invalidation_status: list[StatusChange]
    check_report: str = ""  # state/checks/<date>/report.txt
    thesis: dict[str, Any] | None = None  # 재실행된 thesis — 있으면 스냅샷 + diff
    notes: str = ""
    links: list[str] = field(default_factory=list)
    type: str = field(default="check", init=False)

    def validate(self) -> None:
        """점검 항목의 필수 필드를 검사한다.

        Raises:
            IncompleteEntry: cadence 가 허용 밖이거나, 트리거·무효화 상태가 비었거나,
                thesis 가 검증을 어길 때.
        """
        missing: list[str] = []
        if self.cadence not in CHECK_CADENCES:
            missing.append("cadence ∈ {weekly, monthly, daily}")
        if not self.trigger_status:
            missing.append("trigger_status — 각 trigger 의 상태 (변화 없어도 적는다)")
        if not self.invalidation_status:
            missing.append("invalidation_status — 각 invalidation 의 상태")
        missing += _thesis_problems(self.thesis)
        _reject("점검", missing)

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """점검 항목 마크다운 — 상태 표 둘과 (있으면) thesis diff.

        Args:
            thesis_file: thesis 스냅샷 경로. 있으면 front matter 에 적는다.
            diff_text: 직전 스냅샷 대비 diff. None 이면 diff 절을 넣지 않는다.

        Returns:
            front matter 를 포함한 마크다운.
        """
        fm = self._front_matter({"thesis_snapshot": thesis_file} if thesis_file else {})
        body = [f"# {self.theme} · 점검 ({self.cadence}) · {self.date}", ""]
        if self.check_report:
            body.append(f"- 점검 리포트: `{self.check_report}`")
        body += _status_table("트리거 상태", self.trigger_status)
        body += _status_table("무효화 상태", self.invalidation_status)
        if diff_text is not None:
            body += ["", "## thesis 재실행 diff (논지 표류 추적)", "", "```", diff_text, "```"]
        body += _notes(self.notes)
        body += self._links()
        return fm + "\n".join(body) + "\n"


@dataclass
class Fill:
    """체결 한 건.

    Attributes:
        ticker: 종목 티커.
        price: 체결가.
        shares: 체결 수량. 모르면 None.
    """

    ticker: str
    price: float
    shares: float | None = None


@dataclass
class AddRecord(_Record):
    """사다리 n단 실행 — 가격 조건 + 논지 조건 동시 충족이 전제다 (docs/07 §3).

    Attributes:
        date: 실행일.
        theme: 테마 키.
        step: 사다리 단 (2 또는 3).
        fills: 체결 내역.
        price_move_from_entry: 초기가 대비 등락률 (음수).
        invalidations_fired: 실행 시점 발동 무효화 수.
        triggers_met: 실행 시점 충족 트리거 수.
        triggers_total: 전체 트리거 수.
        judgment: 그때의 판단 — 왜 지금 실행했는가.
        override_reason: 무효화 발동 중 실행했다면 그 이유 (그때 필수).
        links: 관련 저널 항목.
        type: 항목 종류 (`add` 고정).
    """

    date: date
    theme: str
    step: int  # 2 | 3
    fills: list[Fill]
    price_move_from_entry: float  # 초기가 대비 (음수)
    invalidations_fired: int
    triggers_met: int
    triggers_total: int
    judgment: str  # 그때의 판단 — 왜 지금 실행했는가
    override_reason: str = ""  # invalidations_fired > 0 인데 실행했다면 필수 (규칙 위반 기록)
    links: list[str] = field(default_factory=list)
    type: str = field(default="add", init=False)

    @property
    def tag(self) -> str:
        """파일명 종류 토큰 `add<단>` (예 `add2`)."""
        return f"add{self.step}"

    def validate(self) -> None:
        """사다리 항목의 필수 필드를 검사한다.

        Raises:
            IncompleteEntry: 단이 2·3 밖이거나, 체결·판단이 비었거나, 무효화 발동 중인데
                이탈 이유가 없거나, 트리거 수가 앞뒤가 맞지 않을 때.
        """
        missing: list[str] = []
        if self.step not in LADDER_STEPS:
            missing.append("step ∈ {2, 3}")
        if not self.fills:
            missing.append("fills (체결 종목·가격)")
        if _blank(self.judgment):
            missing.append("judgment — 그때의 판단")
        if self.invalidations_fired > 0 and _blank(self.override_reason):
            missing.append(
                "override_reason — 무효화 발동 상태에서 추가 매수는 규칙 위반이다(07 §3). "
                "그래도 했다면 이유를 적어야 기록된다"
            )
        if (
            self.triggers_total <= 0
            or self.triggers_met < 0
            or self.triggers_met > self.triggers_total
        ):
            missing.append("triggers_met/triggers_total")
        _reject("사다리", missing)

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """사다리 항목 마크다운 — 가격·논지 조건, 체결 표, 판단, (있으면) 이탈 사유.

        Args:
            thesis_file: 쓰지 않는다.
            diff_text: 쓰지 않는다.

        Returns:
            front matter 를 포함한 마크다운.
        """
        body = [
            f"# {self.theme} · 사다리 {self.step}단 · {self.date}",
            "",
            f"- 가격 조건: 초기가 대비 {self.price_move_from_entry:+.1%}",
            f"- 논지 조건: 무효화 {self.invalidations_fired}건 · "
            f"트리거 {self.triggers_met}/{self.triggers_total}",
            "",
            *_fills(self.fills),
            "",
            "## 그때의 판단",
            "",
            self.judgment.strip(),
        ]
        if self.override_reason.strip():
            body += [
                "",
                "## 규칙 이탈 사유 (무효화 발동 중 추가 매수)",
                "",
                self.override_reason.strip(),
            ]
        body += self._links()
        return self._front_matter({}) + "\n".join(body) + "\n"


@dataclass
class TpRecord(_Record):
    """익절 실행 항목 (docs/07 §5).

    Attributes:
        date: 실행일.
        theme: 테마 키.
        level: `tp1` · `tp2` · `runner`.
        fills: 체결 내역.
        condition_met: 충족된 조건 (측정값).
        judgment: 그때의 판단.
        new_tier2_stop_price: 상향한 Tier-2 스탑 (본전). `tp1` 이면 필수.
        links: 관련 저널 항목.
        type: 항목 종류 (`tp` 고정).
    """

    date: date
    theme: str
    level: str  # tp1 | tp2 | runner
    fills: list[Fill]
    condition_met: str  # 어떤 조건이 충족됐나 (측정값)
    judgment: str
    new_tier2_stop_price: float | None = None  # tp1 이면 필수 — 본전으로 상향 (07 §5)
    links: list[str] = field(default_factory=list)
    type: str = field(default="tp", init=False)

    @property
    def tag(self) -> str:
        """파일명 종류 토큰 — TP 단계 이름 (예 `tp1`)."""
        return self.level

    def validate(self) -> None:
        """TP 항목의 필수 필드를 검사한다.

        Raises:
            IncompleteEntry: 단계가 허용 밖이거나, 체결·충족 조건·판단이 비었거나, `tp1` 인데
                새 Tier-2 스탑이 없을 때.
        """
        missing: list[str] = []
        if self.level not in TP_LEVELS:
            missing.append("level ∈ {tp1, tp2, runner}")
        if not self.fills:
            missing.append("fills")
        if _blank(self.condition_met):
            missing.append("condition_met")
        if _blank(self.judgment):
            missing.append("judgment")
        if self.level == "tp1" and self.new_tier2_stop_price is None:
            missing.append("new_tier2_stop_price — TP1 체결 후 Tier-2 스탑을 본전으로 상향 (07 §5)")
        _reject("TP", missing)

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """TP 항목 마크다운 — 충족 조건, (있으면) 스탑 상향, 체결 표, 판단.

        Args:
            thesis_file: 쓰지 않는다.
            diff_text: 쓰지 않는다.

        Returns:
            front matter 를 포함한 마크다운.
        """
        body = [
            f"# {self.theme} · {self.level.upper()} · {self.date}",
            "",
            f"- 충족 조건: {self.condition_met}",
        ]
        if self.new_tier2_stop_price is not None:
            body.append(f"- Tier-2 스탑 → {self.new_tier2_stop_price:.2f} (본전 상향, 07 §5)")
        body += ["", *_fills(self.fills), "", "## 판단", "", self.judgment.strip()]
        body += self._links()
        return self._front_matter({}) + "\n".join(body) + "\n"


@dataclass
class ExitRecord(_Record):
    """청산 + 사후 대조 — 캘리브레이션(`docs/10` §4)·전향적 기록(§6)의 입력.

    Attributes:
        date: 청산일.
        theme: 테마 키.
        exit_via: 청산 경로 (`EXIT_VIAS` 중 하나).
        realized_return: 실현 수익률.
        holding_days: 보유 일수.
        triggers_met: 충족 트리거 수.
        triggers_total: 전체 트리거 수.
        invalidations_fired: 발동 무효화 수.
        mechanism_assessment: 메커니즘이 서술대로 작동했는가.
        confidence_assessment: cycle_confidence 가 사후에 적절했는가.
        cycle_confidence: 진입 시 확신도 [0, 1].
        confidence_provenance: 확신도 산출 주체.
        entry_journal: 진입 항목 링크.
        thesis_snapshot: 진입 시점 thesis 스냅샷 경로.
        horizon_elapsed: 청산 시점에 horizon 상한이 지났는가.
        links: 관련 저널 항목.
        notes: 비고.
        type: 항목 종류 (`exit` 고정).
    """

    date: date
    theme: str
    exit_via: str  # tier1 | tier2 | time_stop | tp_complete | human
    realized_return: float
    holding_days: int
    triggers_met: int
    triggers_total: int
    invalidations_fired: int
    mechanism_assessment: str  # 메커니즘이 서술대로 작동했는가 (다른 이유로 맞았을 수 있다)
    confidence_assessment: str  # cycle_confidence 가 사후에 적절했는가
    cycle_confidence: float
    confidence_provenance: str
    entry_journal: str  # 진입 항목 링크
    thesis_snapshot: str  # 진입 시점 thesis 스냅샷
    horizon_elapsed: bool = False  # 청산 시점에 horizon 상한이 지났는가
    links: list[str] = field(default_factory=list)
    notes: str = ""
    type: str = field(default="exit", init=False)

    def validate(self) -> None:
        """청산 항목의 필수 필드를 검사한다.

        Raises:
            IncompleteEntry: 청산 경로·산출 주체가 허용 밖이거나, 트리거·무효화·보유 일수가
                앞뒤가 맞지 않거나, 확신도가 [0, 1] 밖이거나, 평가 문구·링크가 비었을 때.
        """
        missing: list[str] = []
        if self.exit_via not in EXIT_VIAS:
            missing.append("exit_via ∈ {tier1, tier2, time_stop, tp_complete, human}")
        if self.triggers_total <= 0 or not (0 <= self.triggers_met <= self.triggers_total):
            missing.append("triggers_met/triggers_total (트리거 충족률)")
        if self.invalidations_fired < 0:
            missing.append("invalidations_fired")
        if self.exit_via == "tier1" and self.invalidations_fired == 0:
            # Tier-1 은 무효화 관측이다 (docs/07 §4). 0 으로 두면 캘리브레이션이 적중(o=1)으로 센다
            missing.append("invalidations_fired ≥ 1 (tier1 청산은 무효화 관측이다)")
        if _blank(self.mechanism_assessment):
            missing.append("mechanism_assessment")
        if _blank(self.confidence_assessment):
            missing.append("confidence_assessment")
        if not (0.0 <= self.cycle_confidence <= 1.0):
            missing.append("cycle_confidence ∈ [0,1]")
        if self.confidence_provenance not in CONFIDENCE_PROVENANCE:
            missing.append(f"confidence_provenance ∈ {CONFIDENCE_PROVENANCE}")
        if _blank(self.entry_journal):
            missing.append("entry_journal 링크")
        if _blank(self.thesis_snapshot):
            missing.append("thesis_snapshot 경로")
        if self.holding_days < 0:
            missing.append("holding_days")
        _reject("청산", missing)

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """청산 항목 마크다운 — 경로·실현값·트리거 충족률, 메커니즘·확신도 사후 평가.

        Args:
            thesis_file: 쓰지 않는다.
            diff_text: 쓰지 않는다.

        Returns:
            front matter 를 포함한 마크다운.
        """
        rate = self.triggers_met / self.triggers_total if self.triggers_total else float("nan")
        body = [
            f"# {self.theme} · 청산 · {self.date}",
            "",
            f"- 청산 경로: **{self.exit_via}**",
            f"- 실현 수익률: {self.realized_return:+.1%} · 보유 {self.holding_days}일",
            f"- 트리거 충족률: {self.triggers_met}/{self.triggers_total} ({rate:.0%}) · "
            f"무효화 발동 {self.invalidations_fired}건 · horizon 경과 {self.horizon_elapsed}",
            f"- cycle_confidence: {self.cycle_confidence} ({self.confidence_provenance})",
            f"- 진입 항목: `{self.entry_journal}` · thesis: `{self.thesis_snapshot}`",
            "",
            "## 메커니즘 실측 대조 (맞았어도 다른 이유로 맞았을 수 있다)",
            "",
            self.mechanism_assessment.strip(),
            "",
            "## cycle_confidence 사후 평가 (→ docs/10 §4 캘리브레이션 입력)",
            "",
            self.confidence_assessment.strip(),
            *_notes(self.notes),
            *self._links(),
        ]
        return self._front_matter({}) + "\n".join(body) + "\n"


@dataclass
class RejectRecord(_Record):
    """기각 항목 — 기각 대장(`state/rejections.yaml`) 의 원본.

    Attributes:
        date: 기각일.
        theme: 테마 키.
        path: 기각 경로 (`REJECTION_PATHS` 중 하나).
        axis_verdicts: 가치함정 5축 판정.
        cycle_confidence: 확신도. 산출 안 됐으면 None 을 명시한다.
        scoreboard_rank: 스코어보드 순위 (양의 정수).
        scan: 스코어보드 스냅샷 경로.
        reason: 기각 사유.
        override_reason: `path == human` 이면 필수 — 기계 통과를 사람이 편입하지 않은 이유.
        thesis: thesis 전문. 있으면 스냅샷으로 남긴다.
        evidence_refs: 축별 근거 증거 번호.
        links: 관련 저널 항목.
        type: 항목 종류 (`reject` 고정).
    """

    date: date
    theme: str
    path: str  # REJECTION_PATHS
    axis_verdicts: dict[str, str]
    cycle_confidence: float | None  # 산출 안 됐으면 None 을 **명시**
    scoreboard_rank: int
    scan: str
    reason: str
    override_reason: str = ""  # path == human (기계 통과를 사람이 편입 안 함) 이면 필수
    thesis: dict[str, Any] | None = None
    evidence_refs: dict[str, list[int]] = field(default_factory=dict)  # 축별 근거 id
    links: list[str] = field(default_factory=list)
    type: str = field(default="reject", init=False)

    def validate(self) -> None:
        """기각 항목의 필수 필드를 검사한다.

        Raises:
            IncompleteEntry: 경로·5축 판정이 허용 밖이거나, 확신도가 [0, 1] 밖이거나, 순위가
                양수가 아니거나, scan·사유(사람 기각이면 이탈 사유)가 비었거나, thesis 가
                검증을 어길 때.
        """
        missing: list[str] = []
        if self.path not in REJECTION_PATHS:
            missing.append(f"path ∈ {REJECTION_PATHS}")
        missing += _axis_problems(self.axis_verdicts)
        if self.cycle_confidence is not None and not (0.0 <= self.cycle_confidence <= 1.0):
            missing.append("cycle_confidence ∈ [0,1] 또는 None")
        if self.scoreboard_rank <= 0:
            missing.append("scoreboard_rank (양의 정수)")
        if _blank(self.scan):
            missing.append("scan — state/scans/<date>/ 경로")
        if _blank(self.reason):
            missing.append("reason")
        if self.path == "human" and _blank(self.override_reason):
            missing.append("override_reason — 기계가 통과시킨 것을 사람이 편입하지 않은 이유")
        missing += _thesis_problems(self.thesis)
        _reject("기각", missing)

    def render(self, *, thesis_file: str | None = None, diff_text: str | None = None) -> str:
        """기각 항목 마크다운 — 경로·순위·확신도, 5축 표, 기각 사유, (있으면) 이탈 사유.

        Args:
            thesis_file: thesis 스냅샷 경로. 있으면 front matter 에 적는다.
            diff_text: 쓰지 않는다.

        Returns:
            front matter 를 포함한 마크다운.
        """
        fm = self._front_matter({"thesis_snapshot": thesis_file} if thesis_file else {})
        c = "산출되지 않음" if self.cycle_confidence is None else self.cycle_confidence
        body = [
            f"# {self.theme} · 기각 · {self.date}",
            "",
            f"- 기각 경로: **{self.path}** "
            "(정본: docs/10 §5 표 · enum: thesis.schema gate_result.path)",
            f"- 스코어보드 순위: {self.scoreboard_rank} · 스냅샷 `{self.scan}`",
            f"- cycle_confidence: {c}",
            "",
            "## 가치함정 5축 판정",
            "",
            "| 축 | 판정 | evidence_refs |",
            "|---|---|---|",
            *[f"| {a} | {self.axis_verdicts[a]} | {self.evidence_refs.get(a, [])} |" for a in AXES],
            "",
            "## 기각 사유",
            "",
            self.reason.strip(),
        ]
        if self.override_reason.strip():
            body += [
                "",
                "## 기계가 통과시킨 것을 사람이 편입하지 않은 이유",
                "",
                self.override_reason.strip(),
            ]
        body += [
            "",
            "> 이후 12·24개월 수익률은 여기에 쓰지 않는다 — `state/rejections.yaml` 이 "
            "기계적으로 채운다.",
        ]
        body += self._links()
        return fm + "\n".join(body) + "\n"


JournalRecord = EntryRecord | CheckRecord | AddRecord | TpRecord | ExitRecord | RejectRecord


# ---------------------------------------------------------------------------
# 렌더링 보조 (표)
# ---------------------------------------------------------------------------


def _stock_table(stocks: list[StockPlan]) -> list[str]:
    """매매계획 마크다운 표.

    Args:
        stocks: 종목별 계획 (사다리·TP 가 3단씩 있다고 전제한다).

    Returns:
        표 머리와 종목별 행.
    """
    lines = [
        "| 종목 | 역할 | 목표 | 1단 | 2단 | 3단 | Tier2 | 초기가 대비 | 시간스탑 "
        "| TP1 | TP2 | 러너 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in stocks:
        lp = s.ladder_prices
        lw = s.ladder_weights
        lines.append(
            f"| {s.ticker} | {s.role} | {s.target_weight:.1%} | "
            f"{lp[0]:.2f} ({lw[0]:.0%}) | {lp[1]:.2f} ({lw[1]:.0%}) | {lp[2]:.2f} ({lw[2]:.0%}) | "
            f"{s.tier2_stop_price:.2f} | {s.tier2_pct_from_entry:+.1%} | {s.time_stop_date} | "
            f"{s.tp_conditions[0]} | {s.tp_conditions[1]} | {s.tp_conditions[2]} |"
        )
    return lines


def _fills(fills: list[Fill]) -> list[str]:
    """체결 마크다운 표.

    Args:
        fills: 체결 내역.

    Returns:
        표 머리와 체결별 행 (수량을 모르면 빈 칸).
    """
    return ["| 종목 | 가격 | 수량 |", "|---|---|---|"] + [
        f"| {f.ticker} | {f.price:.2f} | {'' if f.shares is None else f.shares} |" for f in fills
    ]


# ---------------------------------------------------------------------------
# 쓰기
# ---------------------------------------------------------------------------


def entry_filename(rec: JournalRecord, suffix: str = "") -> str:
    """저널 항목 파일명. `suffix` 도 테마와 **같은 규칙으로 씻는다.**

    씻지 않으면 `--suffix ../x` 가 `journal/` 밖으로 나가고, `--suffix v1.2` 는 스냅샷 경로
    유도(`_snapshot_path`)에서 `.2` 가 확장자로 먹혀 `-v1` 항목과 같은 파일을 가리킨다 —
    append-only 가드가 엉뚱한 파일을 보게 된다 (2026-08-26 코드 리뷰).

    Args:
        rec: 저널 레코드.
        suffix: 같은 날 같은 종류를 가르는 꼬리표. 비면 붙이지 않는다.

    Returns:
        `YYYY-MM-DD-<theme>-<tag>[-<suffix>].md`.
    """
    tag = _theme_tag(suffix) if suffix else ""
    tail = f"-{tag}" if tag else ""
    return f"{rec.date.isoformat()}-{_theme_tag(rec.theme)}-{rec.tag}{tail}.md"


def _snapshot_path(md_path: Path) -> Path:
    """`<이름>.md` → `<이름>.thesis.yaml`.

    `with_suffix("")` 를 두 번 쓰면 이름 안의 점을 확장자로 먹는다 (`-v1.2.md` → `-v1`).
    확장자를 문자열로 잘라 낸다.

    Args:
        md_path: 마크다운 항목 경로.

    Returns:
        같은 디렉터리의 스냅샷 경로.
    """
    name = md_path.name
    stem = name[: -len(".md")] if name.endswith(".md") else md_path.stem
    return md_path.with_name(stem + THESIS_SUFFIX)


@dataclass(frozen=True)
class Written:
    """`write_record` 가 쓴 파일들.

    Attributes:
        markdown: 마크다운 항목 경로.
        thesis_snapshot: thesis 스냅샷 경로. 남기지 않았으면 None.
        diff_text: 직전 스냅샷 대비 diff. 없으면 None.
    """

    markdown: Path
    thesis_snapshot: Path | None
    diff_text: str | None = None


_NUMBERED = re.compile(r"^(.*?)(?:-(\d+))?$")


def _entry_order(path: Path) -> tuple[str, int, str]:
    """저널 파일의 시간 순 정렬 키 — 같은 날 정정본(`-2`·`-10`)이 원본 뒤에 온다.

    파일명을 그대로 정렬하면 `check-2.md` 가 `check.md` 앞이다(`-` < `.`). 그러면 정정이
    "이전 항목" 이 되고, 사람이 `fired` 로 고친 무효화가 무시된다.
    """
    stem = path.name.removesuffix(THESIS_SUFFIX).removesuffix(".md")
    m = _NUMBERED.match(stem)
    assert m is not None  # 빈 문자열도 맞는 식이다
    return m[1], int(m[2] or 0), path.name


def list_snapshots(jdir: Path, theme: str) -> list[Path]:
    """테마의 thesis 스냅샷을 날짜 순으로 (파일명 앞의 날짜로 정렬).

    Args:
        jdir: 저널 디렉터리.
        theme: 테마 키 (파일명 토큰으로 씻어 찾는다).

    Returns:
        스냅샷 경로 목록 (파일명 오름차순).
    """
    return sorted(jdir.glob(f"*-{_theme_tag(theme)}-*{THESIS_SUFFIX}"), key=_entry_order)


def load_snapshot(path: Path) -> dict[str, Any]:
    """저널 thesis 스냅샷 — `msa.thesis.read_thesis_yaml` 의 `ValueError` 를 `ThesisInvalid` 로
    (CLI 가 MsaError 로 종료 코드 1 을 내도록).

    Args:
        path: 스냅샷 경로.

    Returns:
        thesis dict.

    Raises:
        ThesisInvalid: 파일 내용이 dict 가 아닐 때.
    """
    try:
        return read_thesis_yaml(path)
    except ValueError as e:
        raise ThesisInvalid(f"{path}: thesis 스냅샷이 dict 가 아니다") from e


def write_record(rec: JournalRecord, jdir: Path, *, suffix: str = "") -> Written:
    """검증 → (스냅샷) → 마크다운. 기존 파일은 절대 덮어쓰지 않는다.

    레코드에 thesis 가 있으면 `.thesis.yaml` 스냅샷을 옆에 남기고, 진입 항목이 아니고 같은
    테마의 이전 스냅샷이 있으면 가장 최근 것과의 diff 를 본문에 싣는다.

    두 파일 모두 `atomic_write_text(exclusive=True)` 로 쓴다 — 잘린 항목이 남지 않고, 이미 있는
    파일은 덮지 않는다. 앞선 실행이 스냅샷만 쓰고 끊겼으면(마크다운 없음) 그 스냅샷이 지금
    쓸 것과 **바이트가 같을 때만** 그대로 두고 마크다운을 쓴다 (#36 재실행 복구).

    Args:
        rec: 쓸 레코드.
        jdir: 저널 디렉터리. 없으면 만든다.
        suffix: 같은 날 같은 종류를 가르는 꼬리표.

    Returns:
        쓴 파일 경로와 diff.

    Raises:
        IncompleteEntry: 레코드 검증이 실패할 때.
        JournalImmutable: 마크다운이 이미 있거나, 스냅샷이 이미 있는데 내용이 다를 때.
    """
    rec.validate()
    jdir.mkdir(parents=True, exist_ok=True)
    md_path = jdir / entry_filename(rec, suffix)
    if md_path.exists():
        raise JournalImmutable(
            f"{md_path.name} 이 이미 있다. 저널은 append-only 다 — "
            "suffix 를 주어 새 항목으로 추가하고 "
            "이전 항목을 links 에 적어라."
        )
    thesis_obj: dict[str, Any] | None = getattr(rec, "thesis", None)
    snap_path: Path | None = None
    snap_text: str | None = None
    orphan = False  # 마크다운 없이 남은 스냅샷 — 앞선 실행이 둘 사이에서 끊겼다
    diff_text: str | None = None
    if thesis_obj is not None:
        snap_path = _snapshot_path(md_path)
        snap_text = yaml_text(thesis_obj)
        if snap_path.exists():
            # 같은 바이트면 고치지 않고 그대로 쓴다 — 거부하면 그 항목은 영영 못 쓴다(#36).
            # 다르면 다른 기록이다. append-only 라 덮지 않는다
            if snap_path.read_text(encoding="utf-8") != snap_text:
                raise JournalImmutable(f"{snap_path.name} 이 이미 있다 (append-only).")
            orphan = True
        prev = [p for p in list_snapshots(jdir, rec.theme) if p != snap_path]
        if prev and not isinstance(rec, EntryRecord):
            old = load_snapshot(prev[-1])
            diff_text = render_diff(
                diff_thesis(old, thesis_obj), old_label=prev[-1].name, new_label=snap_path.name
            )
    text = rec.render(thesis_file=snap_path.name if snap_path else None, diff_text=diff_text)
    try:  # 원자적 + 배타적 — 끊겨도 반쪽 항목이 남지 않고, 경합한 쪽을 덮지 않는다 (#35)
        if snap_path is not None and snap_text is not None and not orphan:
            atomic_write_text(snap_path, snap_text, exclusive=True)
        atomic_write_text(md_path, text, exclusive=True)
    except FileExistsError as e:
        raise JournalImmutable(
            f"{md_path.name}: 쓰는 사이에 다른 실행이 같은 항목을 만들었다 (append-only)"
        ) from e
    return Written(markdown=md_path, thesis_snapshot=snap_path, diff_text=diff_text)


# ---------------------------------------------------------------------------
# 읽기 — front matter
# ---------------------------------------------------------------------------

_FENCE = "---\n"


def read_front_matter(path: Path) -> dict[str, Any]:
    """첫 줄 `---` 부터 다음 `---` 줄까지만 읽는다 (본문은 읽지 않는다).

    Args:
        path: 마크다운 항목 경로.

    Returns:
        front matter dict. 파일 경로를 `_path` 키로 더한다.

    Raises:
        ValueError: front matter 가 없거나 닫히지 않았거나 dict 가 아닐 때.
    """
    lines: list[str] = []
    with path.open(encoding="utf-8") as fh:
        if fh.readline() != _FENCE:
            raise ValueError(f"{path}: front matter 없음")
        for line in fh:
            if line == _FENCE:
                break
            lines.append(line)
        else:
            raise ValueError(f"{path}: front matter 없음")
    d = _yaml_load("".join(lines))
    if not isinstance(d, dict):
        raise ValueError(f"{path}: front matter 가 dict 가 아니다")
    d["_path"] = str(path)
    return d


def load_entries(jdir: Path, type_: str | None = None) -> list[dict[str, Any]]:
    """저널 항목의 front matter 를 날짜 순으로. `type_` 로 거른다.

    `README*` 와 front matter 가 없는 서술 항목은 건너뛴다. front matter 가 깨진 파일도
    건너뛰되 경고를 남긴다 — 한 파일이 저널 전체를 못 읽게 하지 않는다.

    Args:
        jdir: 저널 디렉터리.
        type_: 거를 항목 종류. None 이면 전부.

    Returns:
        front matter dict 목록 (파일명 오름차순 = 날짜 순).
    """
    out: list[dict[str, Any]] = []
    for p in sorted(jdir.glob("*.md"), key=_entry_order):
        if p.name.upper().startswith("README"):
            continue
        try:
            fm = read_front_matter(p)
        except ValueError:
            # 자유 서술 항목 — 정상이다. 다만 여는 `---` 이 있는데 못 읽으면 기록이 깨진 것이다
            if p.read_text(encoding="utf-8").startswith("---"):
                log.warning("저널 %s 의 front matter 를 읽지 못해 건너뛴다", p.name)
            continue
        except yaml.YAMLError as e:
            log.warning("저널 %s 의 front matter 가 깨져 건너뛴다: %s", p.name, e)
            continue
        if type_ is None or fm.get("type") == type_:
            out.append(fm)
    return out


# ---------------------------------------------------------------------------
# thesis 재실행 diff (CLI: msa journal diff <theme>)
# ---------------------------------------------------------------------------


def thesis_drift(jdir: Path, theme: str) -> str:
    """테마의 가장 최근 thesis 스냅샷 두 개의 diff (`msa journal diff`).

    Args:
        jdir: 저널 디렉터리.
        theme: 테마 키.

    Returns:
        diff 텍스트. 스냅샷이 2개 미만이면 그 사실을 적은 한 줄.

    Raises:
        ThesisInvalid: 스냅샷 내용이 dict 가 아닐 때.
    """
    snaps = list_snapshots(jdir, theme)
    if len(snaps) < 2:
        return f"{theme}: thesis 스냅샷이 {len(snaps)}개뿐이라 diff 할 쌍이 없다"
    old, new = snaps[-2], snaps[-1]
    return render_diff(
        diff_thesis(load_snapshot(old), load_snapshot(new)), old_label=old.name, new_label=new.name
    )


# ---------------------------------------------------------------------------
# append-only 강제 (git)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """append-only 위반 한 건.

    Attributes:
        path: 바뀐 파일 경로 (저장소 상대).
        status: git 상태 코드 (M 수정 · D 삭제 · R 이름 변경 · T 형식 변경 등).
    """

    path: str
    status: str  # M(수정) D(삭제) R(이름변경) T(형식변경) 등 git 상태 코드

    def render(self) -> str:
        """사람이 읽는 한 줄 `<변경 종류> [<코드>] <경로>`.

        Returns:
            위반 설명 문자열.
        """
        label = {"M": "수정", "D": "삭제", "R": "이름 변경", "T": "형식 변경"}.get(
            self.status[0], "변경"
        )
        return f"{label} [{self.status}] {self.path}"


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """`git -C repo …`. `check` 면 0 아닌 종료는 `RuntimeError` — 조용히 빈 출력을 내지 않는다.

    Args:
        repo: 저장소 경로.
        *args: git 인자.
        check: True 면 0 아닌 종료 코드를 예외로 바꾼다.

    Returns:
        완료된 프로세스 (stdout·stderr 는 UTF-8 문자열).

    Raises:
        RuntimeError: `check` 이고 git 이 0 아닌 코드로 끝났을 때.
    """
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 실패: {r.stderr.strip()}")
    return r


def verify_append_only(
    repo: Path, *, rel: str = JOURNAL_DIRNAME, staged_only: bool = False
) -> list[Violation]:
    """HEAD 에 커밋된 `journal/` 파일이 바뀌었거나 지워졌으면 위반 목록을 돌려준다.

    새 파일(untracked · 새로 add)은 위반이 아니다. `staged_only` 면 인덱스만 본다(pre-commit 용).
    HEAD 가 없는 빈 저장소면 위반 없음.

    Args:
        repo: 저장소 루트 (`.git` 이 있어야 한다).
        rel: 검사할 하위 경로.
        staged_only: True 면 인덱스(스테이징)만 HEAD 와 비교한다.

    Returns:
        위반 목록. 없으면 빈 리스트.

    Raises:
        RuntimeError: `repo` 가 git 저장소가 아니거나 `git diff` 가 실패할 때.
    """
    if not (repo / ".git").exists():
        raise RuntimeError(f"{repo} 는 git 저장소가 아니다")
    if _git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode != 0:
        # 빈 저장소만 통과시킨다. git 자체가 거부하면(예: dubious ownership) 여기서 던진다 —
        # 검사하지 못한 것을 "위반 없음" 으로 읽으면 안 된다.
        _git(repo, "rev-parse", "--git-dir")
        return []
    args = ["diff", "--name-status", "--no-renames", "-M0"]
    args += ["--cached", "HEAD", "--", rel] if staged_only else ["HEAD", "--", rel]
    violations: list[Violation] = []
    for line in _git(repo, *args).stdout.splitlines():
        if not line.strip():
            continue
        status, _, path = line.partition("\t")
        if status.startswith("A"):
            continue
        violations.append(Violation(path=path.strip(), status=status.strip()))
    return violations


def install_hook(repo: Path, *, force: bool = False) -> Path:
    """`.git/hooks/pre-commit` 에 저널 검사를 건다. 이미 있으면 `force` 없이는 건드리지 않는다.

    worktree 처럼 `.git/hooks` 가 없으면 공용 git 디렉터리의 훅 디렉터리를 쓴다. 훅은
    `scripts/journal-precommit.sh` 를 부르는 LF 줄바꿈 셸 스크립트이고 실행 권한을 준다.

    Args:
        repo: 저장소 루트.
        force: True 면 기존 훅을 덮어쓴다.

    Returns:
        쓴 훅 파일 경로.

    Raises:
        FileExistsError: 훅이 이미 있고 `force` 가 아닐 때.
        RuntimeError: 공용 git 디렉터리를 찾는 git 호출이 실패할 때.
    """
    hooks = repo / ".git" / "hooks"
    if not hooks.is_dir():
        # worktree 인 경우 .git 은 파일이다 — 공용 훅 디렉터리를 찾는다
        git_dir = _git(repo, "rev-parse", "--git-common-dir").stdout.strip()
        hooks = (repo / git_dir).resolve() / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    target = hooks / "pre-commit"
    if target.exists() and not force:
        raise FileExistsError(
            f"{target} 이 이미 있다. --force 로 덮어쓰거나 "
            "직접 scripts/journal-precommit.sh 를 호출해라"
        )
    target.write_text(
        "#!/usr/bin/env sh\n"
        'exec "$(git rev-parse --show-toplevel)/scripts/journal-precommit.sh" "$@"\n',
        encoding="utf-8",
        newline="\n",  # Windows 의 CRLF 는 셔뱅을 `sh\r` 로 만들어 훅이 안 돈다
    )
    target.chmod(0o755)
    return target


# ---------------------------------------------------------------------------
# YAML 입력 → 레코드 (CLI `msa journal new --from file.yaml`)
# ---------------------------------------------------------------------------


def _date(v: Any) -> date:
    """`date` 는 그대로, 그 밖에는 문자열로 바꿔 `parse_date` 로 읽는다.

    Args:
        v: 날짜 값.

    Returns:
        `date`.
    """
    return v if isinstance(v, date) else parse_date(str(v))


def record_from_dict(d: dict[str, Any]) -> JournalRecord:
    """YAML 한 덩어리 → 레코드. `type` 키로 분기. 필드가 모자라면 dataclass 생성 자체가 실패한다.

    검증(`validate`)은 하지 않는다 — `write_record` 가 한다.

    Args:
        d: `type` 키를 가진 항목 dict.

    Returns:
        종류에 맞는 레코드.

    Raises:
        IncompleteEntry: `date` 가 없거나, 진입 항목에 옛 `l2_tailwind` 가 있거나, 필드가
            모자라거나 남거나(`TypeError`), `type` 이 `ENTRY_TYPES` 밖일 때.
    """
    t = d.get("type")
    body = {k: v for k, v in d.items() if k != "type"}
    try:
        if "date" not in body:
            raise IncompleteEntry(f"{t} 항목 필드 오류: date 없음")
        body["date"] = _date(body["date"])
        if t == "entry":
            if "l2_tailwind" in body:  # 2026-08-23 L2 제거 이전의 초안 — 조용히 버리지 않는다
                raise IncompleteEntry(
                    "l2_tailwind 는 더 이상 진입 항목의 필드가 아니다 (L2 제거, docs/13 §9 · "
                    "journal/2026-08-23-l2-removed.md) — 줄을 지우고 다시 넣어라"
                )
            stocks = [
                StockPlan(**{**s, "time_stop_date": _date(s["time_stop_date"])})
                for s in body.pop("stocks", [])
            ]
            return EntryRecord(stocks=stocks, **body)
        if t == "check":
            body["trigger_status"] = [StatusChange(**x) for x in body.pop("trigger_status", [])]
            body["invalidation_status"] = [
                StatusChange(**x) for x in body.pop("invalidation_status", [])
            ]
            return CheckRecord(**body)
        if t == "add":
            body["fills"] = [Fill(**x) for x in body.pop("fills", [])]
            return AddRecord(**body)
        if t == "tp":
            body["fills"] = [Fill(**x) for x in body.pop("fills", [])]
            return TpRecord(**body)
        if t == "exit":
            return ExitRecord(**body)
        if t == "reject":
            return RejectRecord(**body)
    except TypeError as e:
        raise IncompleteEntry(f"{t} 항목 필드 오류: {e}") from e
    raise IncompleteEntry(f"type 은 {ENTRY_TYPES} 중 하나여야 한다: {t!r}")


TEMPLATES: dict[str, str] = {
    "entry": """type: entry
date: 2026-09-01
theme: uranium
confidence_provenance: human        # human | referee
scan: state/scans/2026-08-31/
l1_blocks: {A: 0.0, B: 0.0, C: 0.0, D: 0.0, E: 0.0, F: 0.0}
axis_verdicts:
  {unit_demand: cycle, capital_cycle: cycle, substitution: cycle, cost_curve: cycle,
   terminal_risk: warning}
deviated_from_machine: false
deviation_reason: ""                # deviated_from_machine 이면 필수
bear_case: ""                       # 비면 thesis.bear_case 를 쓴다
stocks:
  - ticker: CCJ
    role: anchor
    target_weight: 0.16
    ladder_prices: [0.0, 0.0, 0.0]
    ladder_weights: [0.5, 0.3, 0.2]
    tier2_stop_price: 0.0
    tier2_pct_from_entry: -0.405
    time_stop_date: 2028-03-01
    tp_conditions:
      ["밸류 P50 회복 또는 +2R", "P75 또는 직전 고점 50% 회복", "트레일 −25% 또는 10주선 이탈"]
    tp_prices: [null, null, null]
thesis: {}                          # docs/specs/thesis.schema.yaml 전문
links: []
notes: ""
""",
    "check": """type: check
date: 2026-10-06
theme: uranium
cadence: weekly
check_report: state/checks/2026-10-06/report.txt
trigger_status:
  - {observable: "...", before: pending, after: pending}
invalidation_status:
  - {observable: "...", before: pending, after: pending}
thesis: null                        # 재실행했으면 전문 — 스냅샷 + diff 가 남는다
notes: ""
links: []
""",
    "add": """type: add
date: 2026-11-03
theme: uranium
step: 2
fills: [{ticker: CCJ, price: 0.0, shares: null}]
price_move_from_entry: -0.132
invalidations_fired: 0
triggers_met: 1
triggers_total: 3
judgment: "..."
override_reason: ""
links: []
""",
    "tp": """type: tp
date: 2027-03-02
theme: uranium
level: tp1                          # tp1 | tp2 | runner
fills: [{ticker: CCJ, price: 0.0, shares: null}]
condition_met: "..."
judgment: "..."
new_tier2_stop_price: 0.0           # tp1 이면 필수 (본전 상향)
links: []
""",
    "exit": """type: exit
date: 2027-06-01
theme: uranium
exit_via: tier1                     # tier1 | tier2 | time_stop | tp_complete | human
realized_return: 0.0
holding_days: 0
triggers_met: 0
triggers_total: 3
invalidations_fired: 1              # tier1 이면 1 이상
horizon_elapsed: false
mechanism_assessment: "..."
confidence_assessment: "..."
cycle_confidence: 0.0
confidence_provenance: human
entry_journal: journal/2026-09-01-uranium-entry.md
thesis_snapshot: journal/2026-09-01-uranium-entry.thesis.yaml
notes: ""
links: []
""",
    "reject": """type: reject
date: 2026-08-03
theme: offshore_drilling
path: hard_gate                     # hard_gate | conf_floor | secular_risk | rank_cutoff | human
axis_verdicts:
  {unit_demand: death, capital_cycle: cycle, substitution: warning, cost_curve: cycle,
   terminal_risk: warning}
cycle_confidence: null              # 산출 안 됐으면 null 을 명시
scoreboard_rank: 3
scan: state/scans/2026-08-03/
reason: "..."
override_reason: ""                 # path == human 이면 필수
evidence_refs: {}
thesis: null
links: []
""",
}
