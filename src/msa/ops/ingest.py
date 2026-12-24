"""L3 라운드 산출물(`state/theses/<date>/`) → 운영 파일 적재 — `msa ops ingest-theses`.

`msa research` 는 thesis 를 저장하고 기각 행을 `rejections-pending.yaml` 에 남길 뿐, 저널·기각 대장·
관찰 목록은 건드리지 않는다 (`docs/05` §7 "대장 적재는 M8"). 이 모듈이 그 연결이다 — **기계가 쓸 수
있는 것만 쓰고, 사람의 결정이 필요한 것은 초안으로 남긴다** (`docs/09` §2·§4).

| status | eligible | 기계가 쓰는 것 |
|---|---|---|
| `rejected` | — | 저널 **기각 항목** (`journal/<asof>-<theme>-reject.md` + `.thesis.yaml` 스냅샷) |
|            |   | → 기각 대장 행 (`journal` 열 = 그 항목) |
| `contested` | false | 관찰 목록 행 `reason: contested` (대기 조건 = referee 판정 +
|             |       | key_uncertainties) |
| `passed` | false | 관찰 목록 행 `reason: axis1_unavailable` (축 1 불가가 원인) |
|          |       | 또는 `awaiting_condition` (게이트 사유) |
| `passed` | true | **진입 항목 초안** `state/theses/<date>/journal-draft-<theme>.yaml` |
|          |      | — 저널 항목이 아니다 |

진입 항목을 기계가 쓰지 않는 이유: 진입은 종목·비중·사다리·스탑·TP 와 "기계 권고와 다르게 결정했다면
그 이유" 를 담아야 하고(`docs/09` §2) 그건 사람의 결정이다. 초안은 `msa journal new --from` 이 받는
모양 그대로이며 사람이 채워야 할 필드는 파일 머리 주석과 보고서에 나열한다.

멱등: 기각 대장에 `(theme, rejected_at)` 행이 이미 있으면 건너뛰고 보고한다 — 단, 그 행이 가리키는
저널 기각 항목이 없으면(대장 저장 뒤 저널을 쓰기 전에 끊긴 라운드) 저널 항목만 다시 쓰고
`reject_journal_recovered` 로 보고한다. 대장 행은 건드리지 않는다(#36). 관찰 목록은 테마별
upsert (기존 `added_at` 유지). 진입 초안이 이미 있으면 덮지 않고 `draft_kept` 로 보고한다 — 사람이
채우는 중일 수 있다. 저널은 append-only — 기존 파일은 절대 고치지 않고, 같은 이름의 기각
항목이 이미 있으면 그 경로를 대장 행에 쓴다. **조용히 빠지는 테마는 없다** — 읽지 못했거나 적재할 수
없는 것도 `IngestReport` 에 이름과 이유가 남는다 (`CLAUDE.md` §2).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, cast

import pandas as pd

from msa.coerce import opt_float, opt_int
from msa.config import paths, rel
from msa.io import atomic_write_text, dir_lock, yaml_text
from msa.ops.journal import (
    BLOCKS,
    JournalImmutable,
    RejectRecord,
    entry_filename,
    write_record,
)
from msa.ops.state_files import (
    Rejection,
    WatchItem,
    WatchReason,
    load_rejections,
    load_watchlist,
    save_rejections,
    save_watchlist,
)
from msa.thesis import AXES, gate_status, read_thesis_yaml, theme_of, theses_in

log = logging.getLogger(__name__)

DRAFT_PREFIX = "journal-draft-"

#: 진입 초안에서 사람이 반드시 채워야 하는 필드 — `EntryRecord.validate()` 가 비면 거부하는 것들.
HUMAN_FIELDS_ALWAYS: tuple[str, ...] = (
    "stocks — 종목·역할·목표비중·사다리 3단 가격/배분·Tier-2 스탑·시간스탑·TP 3단 "
    "(L5 매매계획서에서)",
    "deviated_from_machine / deviation_reason — 기계 권고와 다르게 결정했다면 그 이유",
)


# ---------------------------------------------------------------------------
# 보고서
# ---------------------------------------------------------------------------


@dataclass
class Ingested:
    """한 테마의 적재 결과 한 줄 — 무엇을 어디에 썼는가(또는 왜 못 썼는가).

    Attributes:
        theme: 테마 키 (읽지 못한 파일이면 파일 이름에서 얻은 키).
        status: `gate_result.status` 또는 `unreadable`.
        action: 한 일 (`reject_ingested`·`reject_skipped`·`reject_journal_recovered`·
            `reject_blocked`·`watchlist_added`·`watchlist_updated`·`draft_written`·
            `draft_kept`·`unknown_status` 등).
        detail: 설명.
        paths: 쓴(또는 쓸) 파일 경로들.
    """

    theme: str
    status: str  # gate_result.status 또는 "unreadable"
    action: str  # reject_ingested | reject_skipped | reject_journal_recovered |
    #              reject_blocked | watchlist_added | watchlist_updated | draft_written |
    #              draft_kept | unknown_status
    detail: str = ""
    paths: list[str] = field(default_factory=list)


@dataclass
class IngestReport:
    """`msa ops ingest-theses` 한 번의 보고서.

    Attributes:
        asof: 라운드 날짜.
        theses_dir: 읽은 thesis 디렉터리 (저장소 상대 경로).
        scan_dir: 순위를 읽은 스캔 라벨. 없으면 None.
        write: False 면 dry-run (파일을 쓰지 않았다).
        rows: 테마별 적재 결과.
        missing_rank: `scoreboard.csv` 에서 순위를 못 찾은 테마.
        human_todo: 진입 초안을 쓴 테마 → 사람이 채울 필드 목록.
        notes: 비고.
    """

    asof: date
    theses_dir: str
    scan_dir: str | None
    write: bool
    rows: list[Ingested] = field(default_factory=list)
    missing_rank: list[str] = field(default_factory=list)  # scoreboard.csv 에서 순위를 못 찾은 테마
    human_todo: dict[str, list[str]] = field(default_factory=dict)  # 초안별 사람 몫 필드
    notes: list[str] = field(default_factory=list)

    # --- 집계 (보고서 출력과 테스트가 같은 숫자를 본다)
    def count(self, action: str) -> int:
        """`action` 이 같은 행 수.

        Args:
            action: 셀 동작 이름.

        Returns:
            건수.
        """
        return sum(1 for r in self.rows if r.action == action)

    @property
    def n_theses(self) -> int:
        """처리한 thesis 수 (읽지 못한 것 포함)."""
        return len(self.rows)

    @property
    def n_rejected_ingested(self) -> int:
        """저널과 기각 대장에 적재한 기각 수."""
        return self.count("reject_ingested")

    @property
    def n_rejected_skipped(self) -> int:
        """이미 대장에 있어 건너뛴 기각 수."""
        return self.count("reject_skipped")

    @property
    def n_reject_journal_recovered(self) -> int:
        """대장 행은 있는데 빠져 있던 저널 기각 항목을 다시 쓴 수 (#36)."""
        return self.count("reject_journal_recovered")

    @property
    def n_rejected_blocked(self) -> int:
        """적재하지 못한 기각 수."""
        return self.count("reject_blocked")

    @property
    def n_watchlist_upserts(self) -> int:
        """관찰 목록에 추가하거나 갱신한 수."""
        return self.count("watchlist_added") + self.count("watchlist_updated")

    @property
    def n_drafts(self) -> int:
        """쓴 진입 초안 수."""
        return self.count("draft_written")

    @property
    def n_drafts_kept(self) -> int:
        """이미 있어 덮지 않은 진입 초안 수."""
        return self.count("draft_kept")

    def render(self) -> str:
        """보고서를 마크다운 텍스트로 그린다.

        Returns:
            요약 · 테마별 행 · 초안별 사람 몫 · 비고. 끝에 줄바꿈이 붙는다.
        """
        mode = "" if self.write else " (dry-run — 파일을 쓰지 않았다)"
        L = [
            f"# L3 적재 · {self.asof} · {self.theses_dir}{mode}",
            f"스캔: {self.scan_dir or '없음'} · thesis {self.n_theses}개",
            "",
            f"- 기각 → 저널+대장 {self.n_rejected_ingested} · 이미 대장에 있어 건너뜀 "
            f"{self.n_rejected_skipped} · 저널만 복구 {self.n_reject_journal_recovered} · "
            f"적재 불가 {self.n_rejected_blocked}",
            f"- 관찰 목록 upsert {self.n_watchlist_upserts} "
            f"(추가 {self.count('watchlist_added')} · 갱신 {self.count('watchlist_updated')})",
            f"- 진입 초안 {self.n_drafts} · 이미 있어 유지 {self.n_drafts_kept} (저널 항목이 "
            "아니다 — 사람이 채워 `msa journal new --from`)",
        ]
        if self.missing_rank:
            L.append(f"- scoreboard_rank 없음: {', '.join(self.missing_rank)}")
        L.append("")
        for r in self.rows:
            p = f" → {', '.join(r.paths)}" if r.paths else ""
            L.append(f"| {r.theme} | {r.status} | {r.action} | {r.detail}{p}")
        for theme, todo in self.human_todo.items():
            L += ["", f"## {theme} 초안 — 사람이 채울 것"] + [f"- {x}" for x in todo]
        if self.notes:
            L += ["", "## 비고"] + [f"- {n}" for n in self.notes]
        return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# 스캔 스코어보드 (순위 · 블록 6개)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScoreboardView:
    """`state/scans/<date>/scoreboard.csv` 의 순위·블록만. 파일이 없으면 `table=None` 으로
    **명시**.

    Attributes:
        scan_dir: 스캔 디렉터리. 없으면 None.
        table: 테마 인덱스의 스코어보드 표. 파일이 없으면 None.
    """

    scan_dir: Path | None
    table: pd.DataFrame | None

    @property
    def label(self) -> str | None:
        """기록용 라벨 `state/scans/<dir 이름>`. 스캔 디렉터리가 없으면 None."""
        return f"state/scans/{self.scan_dir.name}" if self.scan_dir is not None else None

    def rank(self, theme: str) -> int | None:
        """테마의 스코어보드 순위.

        Args:
            theme: 테마 키.

        Returns:
            순위. 표·테마·`rank` 열이 없거나 값이 비면 None.
        """
        if self.table is None or theme not in self.table.index or "rank" not in self.table.columns:
            return None
        return opt_int(self.table.loc[theme, "rank"])

    def blocks(self, theme: str) -> dict[str, float] | None:
        """A..F 6개 전부 있을 때만 돌려준다 — 일부만 채운 표는 값이 아니다.

        Args:
            theme: 테마 키.

        Returns:
            블록 이름 → 점수. 표·테마·블록 열이 없거나 값 하나라도 비면 None.
        """
        if self.table is None or theme not in self.table.index:
            return None
        if any(b not in self.table.columns for b in BLOCKS):
            return None
        row = self.table.loc[theme]
        vals = {b: opt_float(row[b]) for b in BLOCKS}
        if any(v is None for v in vals.values()):
            return None
        return {b: float(v) for b, v in vals.items() if v is not None}


def load_scoreboard(scan_dir: Path | None) -> ScoreboardView:
    """스캔 디렉터리의 `scoreboard.csv` 를 읽는다.

    Args:
        scan_dir: 스캔 디렉터리. None 이어도 된다.

    Returns:
        `ScoreboardView`. 디렉터리나 파일이 없으면 `table=None`.
    """
    if scan_dir is None or not (scan_dir / "scoreboard.csv").exists():
        return ScoreboardView(scan_dir=scan_dir, table=None)
    return ScoreboardView(
        scan_dir=scan_dir, table=pd.read_csv(scan_dir / "scoreboard.csv", index_col=0)
    )


def resolve_scan_dir(thesis: dict[str, Any], explicit: Path | None) -> Path | None:
    """`--scan` 이 없으면 thesis 가 적어 둔 `inputs.scan_dir` 라벨(`state/scans/<date>`)을 현재
    `state/scans/` 아래에서 찾는다. 못 찾으면 None — 호출자가 보고한다.

    Args:
        thesis: thesis dict.
        explicit: `--scan` 으로 받은 경로. 있으면 그대로 돌려준다.

    Returns:
        스캔 디렉터리, 또는 None.
    """
    if explicit is not None:
        return explicit
    label = (thesis.get("inputs") or {}).get("scan_dir")
    if not label:
        return None
    cand = paths().scans / Path(str(label)).name
    return cand if cand.is_dir() else None


# ---------------------------------------------------------------------------
# thesis → 레코드/행
# ---------------------------------------------------------------------------


def _axis_verdicts(thesis: dict[str, Any]) -> dict[str, str]:
    """`value_trap_axes[*].verdict` 5축 — 저널이 요구하는 모양 (`docs/09` §2).

    Args:
        thesis: thesis dict.

    Returns:
        축 이름 → 판정 문자열. 없는 축은 `"None"`.
    """
    axes = thesis.get("value_trap_axes") or {}
    return {a: str((axes.get(a) or {}).get("verdict")) for a in AXES}


def _evidence_refs(thesis: dict[str, Any]) -> dict[str, list[int]]:
    """축별 `evidence_refs` (증거 번호 목록).

    Args:
        thesis: thesis dict.

    Returns:
        축 이름 → 증거 번호 목록. 없는 축은 빈 리스트.
    """
    axes = thesis.get("value_trap_axes") or {}
    return {a: [int(x) for x in (axes.get(a) or {}).get("evidence_refs", []) or []] for a in AXES}


def _gate(thesis: dict[str, Any]) -> dict[str, Any]:
    """thesis 의 `gate_result`.

    Args:
        thesis: thesis dict.

    Returns:
        `gate_result` dict. 없거나 dict 가 아니면 빈 dict.
    """
    g = thesis.get("gate_result")
    return g if isinstance(g, dict) else {}


def _conf(thesis: dict[str, Any]) -> float | None:
    """thesis 의 `cycle_confidence`.

    Args:
        thesis: thesis dict.

    Returns:
        확신도. 없으면 None.
    """
    c = thesis.get("cycle_confidence")
    return None if c is None else float(c)


def _scan_label(thesis: dict[str, Any], sb: ScoreboardView) -> str:
    """기록에 남기는 스캔 경로 — thesis 가 본 라벨이 우선 (그 결정이 본 스코어보드), 없으면
    `--scan`.

    Args:
        thesis: thesis dict.
        sb: `--scan` 스코어보드.

    Returns:
        스캔 라벨. 둘 다 없으면 빈 문자열.
    """
    label = (thesis.get("inputs") or {}).get("scan_dir")
    return str(label) if label else (sb.label or "")


def reject_record(
    thesis: dict[str, Any], *, asof: date, scoreboard_rank: int | None, scan: str
) -> RejectRecord:
    """기각 thesis → 저널 기각 항목 (기계 작성). `path` 는 `gate_result.path`, 사유는
    `rejections-pending.yaml` 행과 같은 꼴(`rule — reason`). `override_reason` 은 비운다 —
    기계가 기각한 것이므로 "사람이 편입하지 않은 이유" 가 성립하지 않는다.

    Args:
        thesis: 기각된 thesis dict (`theme_id` 필수).
        asof: 기각일.
        scoreboard_rank: 스코어보드 순위. None 이면 0 을 넣어 `validate()` 가 거부하게 둔다.
        scan: 스캔 라벨.

    Returns:
        `RejectRecord` (검증 전).
    """
    g = _gate(thesis)
    path = g.get("path")
    return RejectRecord(
        date=asof,
        theme=str(thesis["theme_id"]),
        path=str(path) if path else "",
        axis_verdicts=_axis_verdicts(thesis),
        cycle_confidence=_conf(thesis),
        scoreboard_rank=int(scoreboard_rank) if scoreboard_rank is not None else 0,  # 0 → 거부
        scan=scan,
        reason=f"{g.get('rule', '')} — {g.get('reason', '')}".strip(" —"),
        thesis=thesis,
        evidence_refs=_evidence_refs(thesis),
        links=[],
    )


def rejection_from_record(rec: RejectRecord, *, journal_path: str) -> Rejection:
    """저널 기각 항목 → 기각 대장 행 (`docs/09` §4). `journal` 열이 저널 항목을 가리킨다.

    Args:
        rec: 저널 기각 항목.
        journal_path: 저널 항목 경로 (저장소 상대).

    Returns:
        `r_12m`·`r_24m` 이 빈 기각 대장 행.
    """
    return Rejection(
        theme=rec.theme,
        rejected_at=rec.date,
        path=rec.path,
        reason=rec.reason,
        cycle_confidence=rec.cycle_confidence,
        scoreboard_rank=rec.scoreboard_rank,
        journal=journal_path,
        scan=rec.scan,
        axis_verdicts=dict(rec.axis_verdicts),
    )


def _waiting_condition_contested(thesis: dict[str, Any]) -> str:
    """referee 의 미해소 판정 + key_uncertainties — 무엇이 관측되면 재검토하는가.

    Args:
        thesis: contested thesis dict.

    Returns:
        ` / ` 로 이은 대기 조건. 둘 다 없으면 게이트 사유(또는 기본 문구).
    """
    g = _gate(thesis)
    parts: list[str] = []
    ruling = g.get("referee_ruling")
    if ruling and str(ruling).strip():
        parts.append(f"referee: {str(ruling).strip()}")
    unc = [str(x).strip() for x in thesis.get("key_uncertainties") or [] if str(x).strip()]
    if unc:
        parts.append("key_uncertainties: " + " · ".join(unc))
    if not parts:
        parts.append(str(g.get("reason") or g.get("rule") or "axis1_contested — 재판정 대기"))
    return " / ".join(parts)


def _watch_reason_ineligible(thesis: dict[str, Any]) -> tuple[str, str]:
    """passed 인데 편입 불가 → (reason, waiting_condition). 축 1 을 쓸 수 없는 것이 원인이면
    `axis1_unavailable`, 아니면 게이트가 적은 사유 그대로 `awaiting_condition`.

    Args:
        thesis: 게이트를 통과했지만 편입 불가인 thesis dict.

    Returns:
        `(관찰 사유, 대기 조건)`.
    """
    g = _gate(thesis)
    a1 = (thesis.get("value_trap_axes") or {}).get("unit_demand") or {}
    gate_note = f"{g.get('rule', '')} — {g.get('reason', '')}".strip(" —") or "게이트 사유 없음"
    if a1.get("axis1_available") is False:
        return "axis1_unavailable", f"축 1 가용 시 재검토 — {gate_note}"
    return "awaiting_condition", gate_note


def watch_item(
    thesis: dict[str, Any],
    *,
    asof: date,
    reason: str,
    waiting_condition: str,
    scan: str,
    thesis_path: Path,
    scoreboard_rank: int | None,
) -> WatchItem:
    """thesis 로 관찰 목록 행을 만든다.

    Args:
        thesis: thesis dict (`theme_id` 필수).
        asof: 올린 날.
        reason: 관찰 사유 (`WATCH_REASONS` 값만 받는다고 가정한다).
        waiting_condition: 대기 조건.
        scan: 스캔 라벨.
        thesis_path: thesis 파일 경로 (저장소 상대로 바꿔 적는다).
        scoreboard_rank: 스코어보드 순위. 없으면 None.

    Returns:
        `WatchItem`.
    """
    return WatchItem(
        theme=str(thesis["theme_id"]),
        added_at=asof,
        reason=cast(WatchReason, reason),  # 호출자가 WATCH_REASONS 값만 준다
        waiting_condition=waiting_condition,
        # 빈 값으로 저장하면 다음 실행이 목록 전체를 못 읽는다 (사람 논지에는 스캔 라벨이 없다)
        scan=scan or NO_SCAN,
        thesis_snapshot=rel(thesis_path),
        journal=None,
        scoreboard_rank=scoreboard_rank,
        note="msa ops ingest-theses 가 올림 (L3 게이트 결과)",
    )


#: 스캔 라벨이 없는 논지의 관찰 행에 적는 값.
NO_SCAN = "(스캔 라벨 없음)"


def upsert_watch(items: list[WatchItem], new: WatchItem) -> tuple[list[WatchItem], bool]:
    """테마별 upsert — 있으면 `added_at` 은 그대로 두고 나머지를 갱신. 반환 (목록, 추가됐는가).

    입력 목록은 바꾸지 않고 새 목록을 돌려준다.

    Args:
        items: 기존 관찰 목록.
        new: 넣을 항목.

    Returns:
        `(새 목록, 새로 추가됐으면 True · 기존 행을 갱신했으면 False)`.
    """
    for i, cur in enumerate(items):
        if cur.theme == new.theme:
            out = list(items)
            out[i] = replace(new, added_at=cur.added_at)
            return out, False
    return [*items, new], True


def entry_draft(
    thesis: dict[str, Any],
    *,
    asof: date,
    scan: str,
    l1_blocks: dict[str, float] | None,
) -> tuple[dict[str, Any], list[str]]:
    """진입 항목 초안 dict (`msa journal new --from` 의 entry 모양) + 사람이 채울 필드 목록.

    기계가 아는 값만 넣는다 — 모르는 값(블록)은 **가짜 0 이 아니라 비운다**: `EntryRecord`
    가 거부하므로 사람이 채울 때까지 저널에 들어가지 않는다.

    Args:
        thesis: 편입 가능으로 통과한 thesis dict (`theme_id` 필수).
        asof: 진입 항목 날짜.
        scan: 스캔 라벨.
        l1_blocks: 스코어보드 A..F 값. None 이면 빈 dict 로 두고 사람 몫에 추가한다.

    Returns:
        `(초안 dict, 사람이 채울 필드 설명 목록)`.
    """
    todo = list(HUMAN_FIELDS_ALWAYS)
    if l1_blocks is None:
        todo.append("l1_blocks — 스코어보드(A..F) 6개 값 (scoreboard.csv 에서 읽지 못했다)")
    d: dict[str, Any] = {
        "type": "entry",
        "date": asof.isoformat(),
        "theme": str(thesis["theme_id"]),
        "confidence_provenance": "referee",  # c 는 L3 referee 파이프라인 산출 (05 §7)
        "scan": scan,
        "l1_blocks": l1_blocks if l1_blocks is not None else {},
        "axis_verdicts": _axis_verdicts(thesis),
        "deviated_from_machine": False,
        "deviation_reason": "",
        "bear_case": str(thesis.get("bear_case") or ""),
        "stocks": [],
        "thesis": thesis,
        "links": [],
        "notes": "",
    }
    return d, todo


def render_draft(d: dict[str, Any], todo: list[str]) -> str:
    """초안 파일 본문 — 머리 주석(사람 몫)과 YAML. 주석은 `yaml.safe_load` 가 무시한다.

    Args:
        d: 초안 dict.
        todo: 머리 주석에 나열할 사람 몫 필드.

    Returns:
        파일 본문 문자열.
    """
    head = [
        "# 진입 항목 초안 — msa ops ingest-theses 가 만들었다. 저널 항목이 아니다.",
        "# 아래를 채운 뒤: msa journal new --from <이 파일>  (비면 EntryRecord 가 거부한다)",
        *[f"#   - {x}" for x in todo],
        "# cycle_confidence 산출 주체: referee (thesis.cycle_confidence_by).",
        "# 사람이 다시 산출했으면 confidence_provenance: human 으로 바꾸고",
        "# thesis.cycle_confidence 를 그 값으로 둔다.",
        "",
    ]
    return "\n".join(head) + yaml_text(d)


# ---------------------------------------------------------------------------
# 라운드 적재
# ---------------------------------------------------------------------------


def _journal_rel(p: Path) -> str:
    """대장·관찰 목록에 적는 저널 경로 — 저장소 안이면 `journal/...`, 밖이면 절대 경로.

    Args:
        p: 저널 항목 경로.

    Returns:
        기록용 경로 문자열.
    """
    return rel(p)


def _lost_reject_journal(
    thesis: dict[str, Any], prior: Rejection | None, *, asof: date, journal_dir: Path
) -> tuple[RejectRecord, Path] | None:
    """대장 행이 가리키는 저널 기각 항목이 없으면, 다시 쓸 레코드와 그 경로 (#36).

    대장을 저장한 뒤 저널을 쓰기 전에 끊긴 라운드가 남기는 모양이다. 레코드의 순위·스캔은
    **대장 행의 값**을 쓴다 — 저널 항목이 대장 행과 어긋나지 않게.

    Args:
        thesis: 같은 라운드의 기각 thesis.
        prior: 이미 대장에 있는 같은 `(theme, rejected_at)` 행. None 이면 행이 없다.
        asof: 라운드 날짜.
        journal_dir: 저널 디렉터리.

    Returns:
        `(레코드, 마크다운 경로)`. 대장 행이 없거나, 저널 항목이 이미 있거나, 대장 행의 `journal`
        열이 이 라운드가 쓸 항목이 아닌 다른 것을 가리키면(사람이 적은 행 등) None — 그때는
        아무것도 쓰지 않는다.
    """
    if prior is None:
        return None
    rec = reject_record(thesis, asof=asof, scoreboard_rank=prior.scoreboard_rank, scan=prior.scan)
    md_path = journal_dir / entry_filename(rec)
    if md_path.exists() or prior.journal != _journal_rel(md_path):
        return None
    return rec, md_path


def ingest_round(
    theses_dir: Path,
    *,
    asof: date,
    scan_dir: Path | None,
    journal_dir: Path,
    rejections_path: Path,
    watchlist_path: Path,
    write: bool = True,
    thesis_paths: Sequence[Path] | None = None,
) -> IngestReport:
    """`state/theses/<date>/` 한 라운드를 저널·기각 대장·관찰 목록·진입 초안으로 적재한다.

    `write=False` 면 같은 판단을 하되 파일을 쓰지 않는다 (레코드 검증은 돌린다 — 쓰기 직전에
    거부될 것을 미리 보고한다).

    `thesis_paths` 를 주면 디렉터리를 훑는 대신 **그 파일들만** 적재한다 — 새 L3 라운드 없이
    이미 있는 thesis(사람 논지·직전 라운드)로 게이트 판정만 하는 경로(`msa run monthly
    --provider none`)가 쓴다. 판정 규칙은 같다; 진입 초안은 `theses_dir` 에 쓴다.

    읽지 못한 thesis 는 `unreadable` 행으로 남기고 계속한다. 저널 기각 항목은 기각 대장이
    저장된 뒤에 쓴다. 그 사이에서 끊긴 라운드는 재실행이 빠진 저널 항목만 다시 쓴다
    (`reject_journal_recovered`). 이미 있는 진입 초안은 덮지 않는다 (`draft_kept`).

    Args:
        theses_dir: 라운드 디렉터리 (`state/theses/<date>/`).
        asof: 라운드 날짜 (기각일·관찰 목록 추가일).
        scan_dir: `--scan` 으로 받은 스캔 디렉터리. None 이면 thesis 의 라벨에서 찾는다.
        journal_dir: 저널 디렉터리.
        rejections_path: `rejections.yaml` 경로.
        watchlist_path: `watchlist.yaml` 경로.
        write: False 면 dry-run.
        thesis_paths: 적재할 thesis 파일들. None 이면 `theses_dir` 을 훑는다.

    Returns:
        테마별 결과와 집계를 담은 `IngestReport`. 적재할 파일이 없으면 비고만 담는다.

    Raises:
        StateFileError: 기존 기각 대장·관찰 목록이 스키마를 어기거나, 대장 저장이 불변 규칙을
            어길 때.
    """
    report = IngestReport(
        asof=asof,
        theses_dir=rel(theses_dir),
        scan_dir=rel(scan_dir) if scan_dir is not None else None,
        write=write,
    )
    # 대장·관찰 목록은 읽고→고쳐→쓰기다. 월간 cron 과 손으로 돌린 적재가 겹치면 늦은 쪽이 앞의
    # 관찰 목록 행을 지운다
    lock = dir_lock(watchlist_path.parent, ".ingest.lock") if write else nullcontext()
    with lock:
        return _ingest_files(
            report,
            theses_dir=theses_dir,
            asof=asof,
            scan_dir=scan_dir,
            journal_dir=journal_dir,
            rejections_path=rejections_path,
            watchlist_path=watchlist_path,
            write=write,
            thesis_paths=thesis_paths,
        )


def _ingest_files(
    report: IngestReport,
    *,
    theses_dir: Path,
    asof: date,
    scan_dir: Path | None,
    journal_dir: Path,
    rejections_path: Path,
    watchlist_path: Path,
    write: bool,
    thesis_paths: Sequence[Path] | None,
) -> IngestReport:
    """`ingest_round` 의 본체 — 호출자가 잠금을 잡고 부른다. 인자는 `ingest_round` 와 같다."""
    files = theses_in(theses_dir) if thesis_paths is None else [Path(f) for f in thesis_paths]
    if not files:
        report.notes.append(
            f"{theses_dir} 에 *.thesis.yaml 이 없다"
            if thesis_paths is None
            else "적재할 thesis 파일이 0개다"
        )
        return report

    ledger = load_rejections(rejections_path)
    ledger_keys = {r.key for r in ledger}
    ledger_by_key = {r.key: r for r in ledger}  # 이번 실행 전에 저장돼 있던 행만
    watch = load_watchlist(watchlist_path)
    new_rows: list[Rejection] = []
    #: 대장이 저장된 **뒤에** 쓸 저널 기각 항목 (레코드, 그 결과 줄).
    deferred: list[tuple[RejectRecord, Ingested]] = []
    sb_cache: dict[Path | None, ScoreboardView] = {}

    for tp in files:
        theme = theme_of(tp)
        try:
            thesis = read_thesis_yaml(tp)
        except Exception as e:  # 한 파일 때문에 라운드가 멈추지 않는다 — 이름과 이유를 남긴다
            report.rows.append(Ingested(theme, "unreadable", "unknown_status", f"읽기 실패: {e}"))
            continue
        status = gate_status(thesis)
        if thesis.get("synthetic"):
            detail = "mock 제공자의 합성 논지라 적재하지 않았다"
            report.rows.append(Ingested(theme, str(status), "unknown_status", detail))
            continue
        sd = resolve_scan_dir(thesis, scan_dir)
        if sd not in sb_cache:
            sb_cache[sd] = load_scoreboard(sd)
        sb = sb_cache[sd]
        if report.scan_dir is None and sb.scan_dir is not None:
            report.scan_dir = rel(sb.scan_dir)
        rank = sb.rank(theme)
        rank_src = "scoreboard.csv"
        if rank is None:
            # thesis 가 연구 시점에 본 순위 — 같은 스캔의 값이다. 스코어보드가 없었음은 보고한다
            r2 = (thesis.get("inputs") or {}).get("scoreboard_rank")
            rank = None if r2 is None else int(r2)
            rank_src = "thesis.inputs.scoreboard_rank" if rank is not None else "없음"
            report.missing_rank.append(theme)
        scan = _scan_label(thesis, sb)
        gate = _gate(thesis)

        if status == "rejected":
            key = (theme, asof.isoformat())
            prior = ledger_by_key.get(key)  # 이번 실행이 더한 행은 없다 — 저장 전이다
            lost = _lost_reject_journal(thesis, prior, asof=asof, journal_dir=journal_dir)
            if lost is not None:
                # 대장 저장 뒤 저널을 쓰기 전에 끊긴 라운드 — 저널 항목만 쓴다. 대장은 그대로
                rec, md_path = lost
                try:
                    rec.validate()
                except Exception as e:
                    report.rows.append(
                        Ingested(
                            theme,
                            status,
                            "reject_blocked",
                            f"대장 행이 가리키는 저널 항목이 없는데 다시 쓸 수 없다: {e}",
                        )
                    )
                    continue
                detail = "대장 행은 있는데 저널 기각 항목이 없다 — 저널 항목만 쓴다 (대장은 그대로)"
                if not write:
                    detail = f"(dry-run) {detail}"
                ing = Ingested(
                    theme, status, "reject_journal_recovered", detail, [_journal_rel(md_path)]
                )
                if write:
                    deferred.append((rec, ing))
                report.rows.append(ing)
                continue
            if key in ledger_keys:
                report.rows.append(
                    Ingested(
                        theme,
                        status,
                        "reject_skipped",
                        "기각 대장에 같은 (theme, rejected_at) 행 있음",
                    )
                )
                continue
            if rank is None:
                report.rows.append(
                    Ingested(
                        theme,
                        status,
                        "reject_blocked",
                        "scoreboard_rank 없음 — 기각 항목은 순위를 요구한다 (09 §2). "
                        "--scan 으로 스코어보드를 주고 다시 돌려라",
                    )
                )
                continue
            rec = reject_record(thesis, asof=asof, scoreboard_rank=rank, scan=scan)
            try:
                rec.validate()
            except Exception as e:
                report.rows.append(
                    Ingested(theme, status, "reject_blocked", f"기각 항목 거부: {e}")
                )
                continue
            md_path = journal_dir / entry_filename(rec)
            jpath = _journal_rel(md_path)
            # **저널을 여기서 쓰지 않는다.** 대장 저장(`save_rejections`)이 루프 끝에 있고
            # 거기서 예외가 나면, 대장에 없는 기각의 저널 항목만 남는다 (append-only 라 지울
            # 수도 없다). 대장이 저장된 뒤에 쓴다 — 순서가 뒤집히면 안 되는 유일한 자리다.
            if md_path.exists():
                detail = f"저널 기각 항목이 이미 있어 그 경로를 대장에 쓴다 (순위 출처 {rank_src})"
            elif write:
                detail = f"저널 기각 항목 + 스냅샷 + 대장 행 (순위 출처 {rank_src})"
            else:
                detail = f"(dry-run) 저널 기각 항목 + 대장 행 예정 (순위 출처 {rank_src})"
            row = rejection_from_record(rec, journal_path=jpath)
            new_rows.append(row)
            ledger_keys.add(key)
            ing = Ingested(theme, status, "reject_ingested", detail, [jpath, rel(rejections_path)])
            if write and not md_path.exists():
                deferred.append((rec, ing))
            report.rows.append(ing)
            continue

        if status == "contested":
            item = watch_item(
                thesis,
                asof=asof,
                reason="contested",
                waiting_condition=_waiting_condition_contested(thesis),
                scan=scan,
                thesis_path=tp,
                scoreboard_rank=rank,
            )
            watch, added = upsert_watch(watch, item)
            report.rows.append(
                Ingested(
                    theme,
                    status,
                    "watchlist_added" if added else "watchlist_updated",
                    "reason=contested",
                    [rel(watchlist_path)],
                )
            )
            continue

        if status == "passed" and not bool(gate.get("portfolio_eligible")):
            reason, cond = _watch_reason_ineligible(thesis)
            item = watch_item(
                thesis,
                asof=asof,
                reason=reason,
                waiting_condition=cond,
                scan=scan,
                thesis_path=tp,
                scoreboard_rank=rank,
            )
            watch, added = upsert_watch(watch, item)
            report.rows.append(
                Ingested(
                    theme,
                    status,
                    "watchlist_added" if added else "watchlist_updated",
                    f"reason={reason}",
                    [rel(watchlist_path)],
                )
            )
            continue

        if status == "passed":
            blocks = sb.blocks(theme)
            d, todo = entry_draft(thesis, asof=asof, scan=scan, l1_blocks=blocks)
            draft_path = theses_dir / f"{DRAFT_PREFIX}{theme}.yaml"
            # 이미 있으면 덮지 않는다 — 사람이 채우는 중일 수 있다(#36). 배타적 쓰기라
            # 확인과 쓰기 사이에 생긴 파일도 덮지 않는다
            kept = draft_path.exists()
            if write and not kept:
                try:
                    atomic_write_text(draft_path, render_draft(d, todo), exclusive=True)
                except FileExistsError:
                    kept = True
            report.human_todo[theme] = todo
            if kept:
                action = "draft_kept"
                detail = "진입 초안이 이미 있어 그대로 둔다 — 새로 만들려면 지우고 다시 돌려라"
            else:
                action = "draft_written"
                detail = "진입 초안 (저널 항목 아님 — 사람이 채운다)"
            if not write:
                detail += " (dry-run)"
            report.rows.append(Ingested(theme, status, action, detail, [rel(draft_path)]))
            continue

        report.rows.append(
            Ingested(
                theme,
                str(status),
                "unknown_status",
                "gate_result.status 가 enum 밖이라 적재하지 않았다",
            )
        )

    if write:
        if new_rows:
            save_rejections(rejections_path, [*ledger, *new_rows])  # 기존 행 불변 — 위반이면 예외
        for rec, ing in deferred:  # 대장이 남은 뒤에야 저널을 쓴다
            try:
                w = write_record(rec, journal_dir)
            except JournalImmutable as e:
                ing.action = "reject_blocked"
                ing.detail = f"대장 행은 남았으나 저널 항목을 쓰지 못했다: {e}"
                continue
            if w.thesis_snapshot:
                ing.paths.append(rel(w.thesis_snapshot))
        if report.n_watchlist_upserts:
            save_watchlist(watchlist_path, watch)
    return report


__all__ = [
    "DRAFT_PREFIX",
    "HUMAN_FIELDS_ALWAYS",
    "IngestReport",
    "Ingested",
    "ScoreboardView",
    "entry_draft",
    "ingest_round",
    "load_scoreboard",
    "reject_record",
    "rejection_from_record",
    "render_draft",
    "resolve_scan_dir",
    "upsert_watch",
    "watch_item",
]
