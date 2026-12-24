"""증거 처리 대장 — 사람이 원문을 열어 확인한 결과를 남기는 자리.

2026-08-25 실사에서 표본의 20% 가 원문에 없는 숫자였다. 리포트는 "먼저 열 것" 을 찍어
주지만(`l3.evidence_triage`), **사람이 열어서 확인한 결과가 남을 곳이 없었다.** 그래서
같은 문서를 매일 다시 열게 되고, 결국 아무도 안 연다. 이 모듈이 그 자리다.

`journal/` 과 같은 append-only 규약이다 (`CLAUDE.md` §6) — 같은 `evidence_id` 를 다시 쓰지
못한다. 생각이 바뀌면 항목을 고치는 것이 아니라 **재판별**(`msa research`)이다. 대장을
고칠 수 있으면 대장이 검증하는 대상이 대장 자신이 되어 버린다.

## 판정 셋의 뜻 (임계를 만들지 않는다)

| verdict | 뜻 | 점수에 미치는 영향 (`triage.theme_trust`) |
|---|---|---|
| `confirmed` | 원문에서 그 숫자를 찾았다 | `verified` 로 계상 → 증거품질이 오른다 |
| `refuted` | 원문에 없거나 다른 뜻이다 | **J 상한이 `EVIDENCE_CAP_REFUTED`(0.25) 로** |
| `unresolvable` | 열었지만 판단 못 하겠다 (페이월·모호) | **아무 영향 없음** |

`unresolvable` 이 아무것도 안 하는 것이 의도다 — 사람이 시간을 썼다는 사실이 증거를
검증하지는 않는다.

## 관문 ③ 이 읽는 뜻 (`sector._evidence`, #37)

관문 ③ 에서 **처리됨은 `confirmed`·`refuted` 뿐이다.** `unresolvable` 로 적은 id 는 미처리로
남아 관문이 막히고, 사유에 "판단 불가 n건" 이 따로 적힌다 — 같은 문서를 다시 열어도 대개
같으니, 다른 출처로 확인해 `supersedes` 로 덧붙이거나 재판별을 받는다. 대장 파일을 읽지
못한 테마는 반박 0건이 아니라 **미확인**이라 관문 ③ 을 넘지 못한다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from msa.io import atomic_write_text

#: 사람이 낼 수 있는 판정. 비율·임계를 두지 않는다 — 셋 중 하나다.
VERDICTS = ("confirmed", "refuted", "unresolvable")


@dataclass(frozen=True)
class Resolution:
    """대장 한 줄. `evidence_id` 는 그 테마 thesis 안의 증거 번호다.

    `supersedes` 가 참이면 **같은 `evidence_id` 의 앞 기록을 대체한다.** 앞 기록을 지우지
    않고 뒤에 덧붙이므로 append-only 가 유지된다 — `journal/` 이 "생각이 바뀌면 새 항목을
    추가하고 이전 항목을 링크한다" 고 하는 것과 같은 방식이다 (`CLAUDE.md` §6).

    이 필드가 필요했던 이유: 2026-08-29 에 `managed_care` [17] 을 `unresolvable`(403)로
    적었는데, 나중에 같은 문서가 열려 **판정이 뒤집혔다.** 고칠 수 없고 다시 쓸 수도 없으면
    대장은 첫 판정에 영원히 묶인다.

    Attributes:
        evidence_id: 그 테마 thesis 안의 증거 번호.
        resolved_by: 원문을 확인한 사람.
        date: 확인한 날짜 문자열.
        verdict: 판정 — `VERDICTS` 중 하나.
        note: 근거 메모. 비어도 된다.
        supersedes: 참이면 같은 `evidence_id` 의 앞 기록을 대체한다.
    """

    evidence_id: int
    resolved_by: str
    date: str
    verdict: str
    note: str = ""
    supersedes: bool = False


def path_for(root: Path, theme: str) -> Path:
    """테마의 대장 파일 경로.

    Args:
        root: 대장 디렉터리 (`state/evidence_resolutions/`).
        theme: 테마 키.

    Returns:
        `<root>/<theme>.yaml`.
    """
    return Path(root) / f"{theme}.yaml"


def load(root: Path, theme: str) -> list[Resolution]:
    """대장 **전문**을 파일 순서 그대로 읽는다 (승계된 옛 기록 포함).

    Args:
        root: 대장 디렉터리.
        theme: 테마 키.

    Returns:
        파일에 적힌 순서의 `Resolution` 목록. 파일이 없거나 비면 빈 리스트.

    Raises:
        ValueError: `verdict` 가 `VERDICTS` 밖이거나 `evidence_id` 가 정수가 아닐 때.
    """
    p = path_for(root, theme)
    if not p.exists():
        return []
    raw: Any = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    out = [Resolution(**dict(r)) for r in raw]
    for e in out:
        # 손으로 고친 대장의 오타(`Refuted`)는 어느 판정으로도 세어지지 않아 반박이 사라진다
        if e.verdict not in VERDICTS:
            raise ValueError(f"{p}: verdict 는 {VERDICTS} 중 하나여야 한다: {e.verdict!r}")
        if not isinstance(e.evidence_id, int):
            raise ValueError(f"{p}: evidence_id 는 정수여야 한다: {e.evidence_id!r}")
    return out


def effective(root: Path, theme: str) -> list[Resolution]:
    """**오늘 유효한 판정만** — 같은 `evidence_id` 는 마지막 기록이 이긴다.

    점수(`triage.theme_trust`)가 읽는 것은 이것이다. `load` 는 이력 전문이라 옛 판정이
    섞여 있고, 그것을 그대로 점수에 넣으면 뒤집힌 판정이 두 번 세어진다.

    Args:
        root: 대장 디렉터리.
        theme: 테마 키.

    Returns:
        `evidence_id` 마다 마지막 기록 하나씩, `evidence_id` 오름차순.
    """
    latest: dict[int, Resolution] = {}
    for e in load(root, theme):
        latest[e.evidence_id] = e
    return [latest[k] for k in sorted(latest)]


def append(root: Path, theme: str, entry: Resolution) -> Path:
    """항목 하나를 덧붙인다. **덮어쓰기는 거부한다** (`CLAUDE.md` §6).

    기존 기록을 모두 읽고 새 항목을 끝에 붙여 파일 전체를 다시 쓴다. 디렉터리가 없으면 만든다.

    Args:
        root: 대장 디렉터리.
        theme: 테마 키.
        entry: 덧붙일 항목.

    Returns:
        쓴 대장 파일 경로.

    Raises:
        ValueError: `verdict` 가 `VERDICTS` 밖이거나, 같은 `evidence_id` 가 이미 있는데
            `supersedes` 가 거짓이거나, `supersedes` 가 참인데 앞 기록이 없을 때.
    """
    if entry.verdict not in VERDICTS:
        raise ValueError(f"verdict 는 {VERDICTS} 중 하나여야 한다: {entry.verdict!r}")
    existing = load(root, theme)
    if any(e.evidence_id == entry.evidence_id for e in existing) and not entry.supersedes:
        raise ValueError(
            f"evidence_id {entry.evidence_id} 는 이미 있다 — 대장은 append-only 다. "
            "판정이 뒤집혔으면 `supersedes=True` 로 **덧붙여라** (앞 기록은 남는다). "
            "앞 기록을 지우거나 고치는 경로는 없다"
        )
    if entry.supersedes and not any(e.evidence_id == entry.evidence_id for e in existing):
        raise ValueError(
            f"evidence_id {entry.evidence_id} 는 대장에 없다 — 승계할 앞 기록이 없으면 "
            "`supersedes=True` 를 붙이지 않는다"
        )
    rows = [asdict(e) for e in [*existing, entry]]
    # 원자적 쓰기 — 다시 쓰다 끊겨 잘린 대장은 앞 기록이 사라진 채로 읽힌다 (#35)
    return atomic_write_text(
        path_for(root, theme), yaml.safe_dump(rows, allow_unicode=True, sort_keys=False)
    )


def summary(entries: Sequence[Resolution]) -> dict[str, int]:
    """판정별 건수. 세 칸은 항상 있다 — 0 건도 사실이다.

    **유효 판정을 세려면 `effective()` 의 결과를 넘긴다.** `load()` 를 그대로 넘기면
    승계된 옛 판정까지 세어진다.

    Args:
        entries: 셀 대장 항목들.

    Returns:
        `VERDICTS` 각각을 키로 한 건수 dict.
    """
    return {v: sum(1 for e in entries if e.verdict == v) for v in VERDICTS}
