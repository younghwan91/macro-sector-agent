"""`msa doctor` — 이 머신에서 무엇을 돌릴 수 있는지 한 번에 알려준다.

처음 온 사람은 스토어·`claude` CLI·`FRED_API_KEY` 중 무엇이 빠졌는지를 각 명령이 실패할 때
하나씩 알게 됐다. 여기서 한 번에 점검하고, 빠진 것마다 다음 행동을 한 줄로 적고, **지금 가진 것으로
돌릴 수 있는 명령**을 함께 보여 준다.

상태 네 가지:

| 상태 | 뜻 | 종료코드 |
|---|---|---|
| `ok` | 쓸 수 있다 | 0 |
| `warn` | 쓸 수 있지만 알아야 할 것이 있다 (스토어가 뒤처짐 · CLI 대신 API 키) | 0 |
| `missing` | 없다. 그 기능만 못 쓴다 — 처음 온 사람의 정상 상태다 | 0 |
| `fail` | 있는데 망가졌다 (스토어를 열 수 없음 · `state/` 에 쓸 수 없음) | **1** |

없는 것을 오류로 다루지 않는다: 스토어가 없는 사람에게 종료코드 1 을 주면 데모조차 못 돌리는
줄 안다.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from msa.config import paths
from msa.settings import ENV_FRED_API_KEY, anthropic_key_present, env_value

#: `prices` 가 오늘보다 이만큼 넘게 뒤처지면 `msa data status`·`msa doctor` 가 적재를 권한다.
#: 거래일 기준 3일(주말+공휴일 한 번)이면 정상 범위다 — 그 이상은 적재를 건너뛴 것이다.
#: 이 저장소는 적재를 하지 않는다 (`docs/18` §6): 실제 적재는 `portfolio-research`
#: (`~/git/portfolio-research`, 옛 이름 `opt_portfolio`)의 `opt-factor ingest` 가 한다.
STORE_LAG_WARN_DAYS = 4

Status = Literal["ok", "warn", "missing", "fail"]

#: 안내 문구를 어느 셸 문법으로 쓸지. Windows 의 빠른 시작은 PowerShell 이다(README) —
#: `export` 를 그대로 붙여 넣으면 PowerShell 은 명령을 못 찾는다.
_WINDOWS = os.name == "nt"


def _set_env_hint(name: str) -> str:
    """지금 셸에서 환경변수 하나를 거는 한 줄."""
    return f'$env:{name} = "..."' if _WINDOWS else f"export {name}=..."


#: 스토어가 없을 때 다음 행동. 무료 데이터 적재는 아직 없다 — 있는 척하지 않는다.
_NO_STORE_HINT = (
    "스토어는 지금 Sharadar(유료) 벌크로만 만들 수 있다 — 적재는 "
    "https://github.com/younghwan91/portfolio-research 의 opt-factor ingest. "
    "무료 데이터 적재는 준비 중이다 "
    "(docs/superpowers/plans/2026-12-06-accessibility-roadmap.md P2). "
    "그 전까지는 데모로 산출물 형식을 본다. 경로가 다르면 MSA_DUCKDB 로 지정한다."
)


@dataclass(frozen=True)
class Check:
    """점검 항목 하나의 결과.

    Attributes:
        key: 기계용 이름 (`state`·`store`·`llm`·`fred`).
        label: 사람이 읽는 이름.
        status: `ok`·`warn`·`missing`·`fail` 중 하나.
        detail: 현재 상태 설명 한 줄.
        hint: 다음 행동 한 줄. `ok` 이면 출력하지 않는다.
    """

    key: str
    label: str
    status: Status
    detail: str
    hint: str | None = None


@dataclass(frozen=True)
class Report:
    """점검 결과 전체.

    Attributes:
        checks: 점검 항목들 (`diagnose` 가 정한 순서).
    """

    checks: tuple[Check, ...]

    def _status(self, key: str) -> Status:
        """`key` 점검 항목의 상태.

        Args:
            key: 점검 항목 이름.

        Returns:
            그 항목의 상태.

        Raises:
            StopIteration: 그 이름의 항목이 없을 때.
        """
        return next(c.status for c in self.checks if c.key == key)

    @property
    def exit_code(self) -> int:
        """`fail` 이 하나라도 있으면 1, 아니면 0 (`missing` 은 오류가 아니다)."""
        return 1 if any(c.status == "fail" for c in self.checks) else 0

    def runnable(self) -> list[tuple[str, str]]:
        """지금 상태로 돌릴 수 있는 명령과 이유. 순서는 처음 온 사람이 해 볼 순서다.

        Returns:
            `(명령, 설명)` 목록. 데모·설치 확인은 늘 들어가고, 스토어·LLM·FRED 상태에 따라
            명령이 더해진다.
        """
        out: list[tuple[str, str]] = [
            (
                "msa demo",
                "키·데이터 없이 합성 스토어로 일일 파이프라인 전체 (스캔→명단→다이제스트)",
            ),
            ("uv run python scripts/demo.py", "L3 판별 한 라운드 재생 (녹화 응답)"),
            (
                "make check",
                "설치 확인 — 린트·타입·테스트 (make 가 없으면 CONTRIBUTING.md 의 네 줄)",
            ),
        ]
        store = self._status("store") in ("ok", "warn")
        llm = self._status("llm")
        if store:
            out += [
                ("msa scan", "L1 테마 스코어보드"),
                ("msa picks <theme>", "테마 명단 (하드 제외 통과 종목)"),
                ("msa run daily", "일일 다이제스트 — state/daily/<date>/digest.md"),
                ("msa backtest l1", "관문 0 백테스트 (Sharadar 스토어 기준)"),
            ]
        if store and llm == "ok":
            out += [
                ("msa research <theme>", "L3 가치함정 판별 (로컬 claude CLI)"),
                ("msa run monthly", "스캔 → L3 → 명단 → 포트 전체"),
            ]
        elif store and llm == "warn":
            out.append(
                (
                    "msa research <theme> --provider anthropic",
                    "L3 판별 — API 크레딧 사용, haiku 한정",
                )
            )
        if self._status("fred") == "ok":
            out.append(("msa data fred-fetch", "FRED 실물 참조·CPI 적재 (축 1)"))
        out.append(("msa journal template <type>", "결정 저널 항목 초안"))
        return out


def _check_state(state: Path) -> Check:
    """산출물 디렉터리에 쓸 수 있는지 본다. 없으면 가장 가까운 존재하는 조상의 권한을 본다.

    Args:
        state: 산출물 루트 (`MSA_STATE`).

    Returns:
        쓸 수 없으면 `fail`, 아니면 `ok`.
    """
    label = "산출물 디렉터리"
    probe = state
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if not os.access(probe, os.W_OK):
        return Check(
            "state",
            label,
            "fail",
            f"{state} 에 쓸 수 없다 ({probe} 쓰기 권한 없음)",
            "MSA_STATE 로 쓸 수 있는 경로를 지정한다",
        )
    note = "" if state.exists() else " (첫 실행 때 만들어진다)"
    return Check("state", label, "ok", f"{state}{note}")


def _check_store(db: Path, today: date) -> Check:
    """DuckDB 스토어를 열어 마지막 가격일과 오늘의 거리를 본다 (읽기만 한다).

    Args:
        db: 스토어 경로 (`MSA_DUCKDB`).
        today: 비교 기준일 (달력일 차이를 센다).

    Returns:
        없으면 `missing`, 열 수 없거나 `prices` 가 비면 `fail`,
        `STORE_LAG_WARN_DAYS` 보다 뒤처지면 `warn`, 아니면 `ok`.
    """
    label = "DuckDB 스토어"
    if not db.exists():
        return Check("store", label, "missing", f"{db} 없음 — scan·picks·run 불가", _NO_STORE_HINT)

    import duckdb

    from msa.data.store import Store, StoreError, store_note

    try:
        with Store(db) as s:
            end = s.store_end()
            note = store_note(s.meta())
    except (StoreError, duckdb.Error, OSError) as e:
        first = str(e).splitlines()[0] if str(e) else type(e).__name__
        return Check(
            "store",
            label,
            "fail",
            f"{db} 를 열 수 없다: {first}",
            "다른 프로세스가 쓰는 중인지, 적재가 끝까지 됐는지 확인한다 (msa data status)",
        )
    if end is None:
        return Check("store", label, "fail", f"{db} 의 prices 가 비어 있다", "적재를 다시 확인한다")
    db_s = f"{db} · {note}" if note else str(db)
    lag = (today - end).days
    if lag > STORE_LAG_WARN_DAYS:
        return Check(
            "store",
            label,
            "warn",
            f"{db_s} · 기준일 {end} · {lag}일 전 (기준 {STORE_LAG_WARN_DAYS}일) — "
            "리포트의 가격·낙폭은 이 날짜 기준이다",
            "적재 방법: msa data status 출력 참조",
        )
    return Check("store", label, "ok", f"{db_s} · 기준일 {end} · {lag}일 전")


def _check_llm(which: Callable[[str], str | None]) -> Check:
    """L3 용 LLM 경로를 본다 — `claude` CLI 가 먼저, 없으면 Anthropic API 키.

    Args:
        which: 실행 파일 탐색 함수 (`shutil.which` 와 같은 꼴, 테스트가 바꿔 끼운다).

    Returns:
        CLI 가 있으면 `ok`, API 키만 있으면 `warn`, 둘 다 없으면 `missing`.
    """
    label = "L3 LLM (research)"
    cli = which("claude")
    if cli:
        return Check("llm", label, "ok", f"claude CLI {cli} — 기본 제공자 claude_code")
    if anthropic_key_present():
        return Check(
            "llm",
            label,
            "warn",
            "claude CLI 없음 · ANTHROPIC_API_KEY 있음 — "
            "--provider anthropic 로만 돈다 (크레딧 사용)",
            "구독으로 돌리려면 Claude Code CLI 를 설치한다: https://docs.claude.com/en/docs/claude-code",
        )
    return Check(
        "llm",
        label,
        "missing",
        "claude CLI 도 ANTHROPIC_API_KEY 도 없다 — research 불가 (scan·picks 는 LLM 없이 돈다)",
        "Claude Code CLI 설치: https://docs.claude.com/en/docs/claude-code",
    )


def _check_fred() -> Check:
    """`FRED_API_KEY` 가 설정됐는지 본다 (네트워크로 확인하지 않는다).

    Returns:
        설정됐으면 `ok`, 아니면 `missing`.
    """
    label = ENV_FRED_API_KEY
    if env_value(ENV_FRED_API_KEY) is not None:
        return Check("fred", label, "ok", "설정됨")
    return Check(
        "fred",
        label,
        "missing",
        "없음 — L1 축 1 의 FRED 실물 참조·CPI 가 data_missing 으로 남는다",
        "무료 키: https://fred.stlouisfed.org/docs/api/api_key.html → "
        + _set_env_hint(ENV_FRED_API_KEY),
    )


def diagnose(
    *, today: date | None = None, which: Callable[[str], str | None] = shutil.which
) -> Report:
    """환경을 점검한다. 아무것도 쓰지 않고, 네트워크를 부르지 않는다.

    Args:
        today: 스토어 신선도 비교 기준일. None 이면 로컬 달력의 오늘.
        which: 실행 파일 탐색 함수 (기본 `shutil.which`).

    Returns:
        산출물 디렉터리·스토어·LLM·FRED 순서의 점검 결과.
    """
    p = paths()
    day = today or date.today()
    return Report(
        checks=(
            _check_state(p.state),
            _check_store(p.duckdb, day),
            _check_llm(which),
            _check_fred(),
        )
    )


_MARK: dict[Status, str] = {"ok": "[ok]  ", "warn": "[경고]", "missing": "[없음]", "fail": "[오류]"}


def render(rep: Report) -> str:
    """점검 결과와 돌릴 수 있는 명령을 사람이 읽는 텍스트로 만든다.

    Args:
        rep: `diagnose` 결과.

    Returns:
        줄바꿈으로 이은 리포트 문자열.
    """
    lines = ["환경 점검", ""]
    for c in rep.checks:
        lines.append(f"{_MARK[c.status]} {c.label}: {c.detail}")
        if c.hint and c.status != "ok":
            lines.append(f"        → {c.hint}")
    lines += ["", "지금 돌릴 수 있는 명령", ""]
    width = max(len(cmd) for cmd, _ in rep.runnable())
    lines += [f"  {cmd.ljust(width)}  {why}" for cmd, why in rep.runnable()]
    return "\n".join(lines)
