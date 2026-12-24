"""케이던스 → crontab / systemd 타이머 텍스트 (`docs/09-operations.md` §1).

| 주기 | cron | 명령 |
|---|---|---|
| 월간 (1영업일) | `1-3일 07:00` + `msa ops due monthly` | `msa run monthly` |
| 주간 (월요일) | `월 07:30` | `msa run weekly` (스캔 + `check --weekly`) |
| 일간 (평일) | `평일 18:30` | `msa run daily --send` (다이제스트 + `check --daily` 내장) |
| 분기 (1·4·7·10월 1영업일) | `1-3일 08:00` + `due quarterly` | calibration · rejections |

월간(`msa run monthly`, 배선 W4)은 스캔→상위 K→L3→적재→L4→L5 를 잇고 **제안·초안**에서 끝난다
(`docs/09` §1 "기계 vs 사람"). 기본 `--provider none` 은 L3 를 부르지 않고 사람
논지/직전 thesis 만 찾는다; L3 까지 돌리려면 cron 행에 `--provider claude_code`(로컬 CLI, API
크레딧 0)를 사람이 붙인다. (분기의 `msa macro` 모순 감사는
2026-08-23 L2 제거와 함께 없어졌다 — `docs/13` §9.)

cron 은 "1영업일" 을 표현하지 못하므로 1~3일에 매일 깨우고 `msa ops due <cadence>` 가 그날이
그 달의 첫 평일일 때만 0 을 돌려준다. 두 한계를 숨기지 않고 여기 적는다: 미국 공휴일은 보지
않는다(1월 1일이 평일이면 그날 돈다). **놓친 날을 따라잡지 않는다** — 첫 평일에 기계가 꺼져
있었으면 그 달은 사람이 직접 돌린다. **아무것도 설치하지 않는다** — 출력을 사람이 `crontab -e` 에
붙인다.

cron 의 PATH 는 `/usr/bin:/bin` 뿐이다. 그래서 출력에 `PATH=` 줄을 넣는다 — 만든 순간의 `uv`·
`claude` 위치를 앞에 붙인다. 이 줄이 없던 시절(2026-08-28 daily.log) `msa run daily` 의 판별
단계가 `claude` 를 못 찾아 매번 skipped 였다.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path, PurePosixPath

from msa.config import REPO_ROOT

CADENCES = ("monthly", "weekly", "daily", "quarterly")


@dataclass(frozen=True)
class Job:
    """케이던스 하나의 예약 작업.

    Attributes:
        cadence: 케이던스 이름 (`CADENCES` 중 하나).
        when: cron 5필드.
        on_calendar: systemd `OnCalendar` 값 (`when` 과 같은 시각).
        commands: 차례로 돌릴 `msa …` 명령.
        gate: `msa ops due <gate>` 로 거를 케이던스. 거르지 않으면 None.
        note: 사람이 읽는 설명 (cron 주석·systemd Description).
    """

    cadence: str
    when: str  # cron 5필드
    on_calendar: str  # systemd OnCalendar — `when` 과 같은 시각
    commands: tuple[str, ...]
    gate: str | None  # `msa ops due <cadence>` 로 거를지
    note: str

    def command_chain(self, runner: str) -> str:
        """`runner msa …` 를 `&&` 로 잇고, 게이트가 있으면 `msa ops due <gate>` 를 앞에 둔다.

        Args:
            runner: 명령 앞에 붙일 실행기 (예 `uv run`).

        Returns:
            셸 명령 한 줄.
        """
        chain = " && ".join(f"{runner} {c}" for c in self.commands)
        if self.gate:
            chain = f"{runner} msa ops due {self.gate} && {chain}"
        return chain


JOBS: tuple[Job, ...] = (
    Job(
        "monthly",
        "0 7 1-3 * *",
        "*-*-01..03 07:00:00",
        ("msa run monthly",),
        "monthly",
        "L1 전수 스캔 → 상위 K L3 → L4 → L5 (제안·초안까지) → 사람 검토 "
        "30~60분. L3 까지 돌리려면 `--provider claude_code` 를 붙인다 "
        "(기본 none = L3 미호출)",
    ),
    Job(
        "weekly",
        "30 7 * * 1",
        "Mon *-*-* 07:30:00",
        ("msa run weekly",),
        None,
        "L1 스캔 갱신 + 보유 포지션 트리거·무효화 점검 — 사람 5~10분",
    ),
    Job(
        "daily",
        "30 18 * * 1-5",
        "Mon..Fri *-*-* 18:30:00",
        ("msa run daily --send",),
        None,
        "후보 다이제스트 + 무효화·사다리·TP·시간스탑 확인 (check 내장) — 알림·요약 시에만 본다",
    ),
    Job(
        "quarterly",
        "0 8 1-3 1,4,7,10 *",
        "*-01,04,07,10-01..03 08:00:00",
        ("msa ops calibration", "msa ops rejections-update"),
        "quarterly",
        "캘리브레이션 · 기각 대장 12·24M 갱신",
    ),
)


def first_business_day(d: date) -> date:
    """그 달의 첫 평일 (월~금). 공휴일 미고려 — 모듈 docstring 참조.

    Args:
        d: 그 달의 아무 날.

    Returns:
        그 달 1일 이후 첫 월~금 날짜.
    """
    x = d.replace(day=1)
    while x.weekday() >= 5:
        x += timedelta(days=1)
    return x


def is_due(cadence: str, today: date) -> bool:
    """오늘이 그 케이던스를 돌릴 날인가 (`msa ops due`).

    월간은 그 달 첫 평일, 분기는 1·4·7·10월의 첫 평일, 주간은 월요일, 일간은 평일.
    공휴일은 보지 않는다.

    Args:
        cadence: 케이던스 이름.
        today: 판정할 날짜.

    Returns:
        돌릴 날이면 True.

    Raises:
        ValueError: `cadence` 가 `CADENCES` 밖일 때.
    """
    if cadence == "monthly":
        return today == first_business_day(today)
    if cadence == "quarterly":
        return today.month in (1, 4, 7, 10) and today == first_business_day(today)
    if cadence == "weekly":
        return today.weekday() == 0
    if cadence == "daily":
        return today.weekday() < 5
    raise ValueError(f"cadence ∈ {CADENCES}: {cadence!r}")


#: cron·systemd 가 기본으로 주는 PATH — 여기에 `uv`·`claude` 의 디렉터리를 앞에 붙인다.
BASE_PATH: tuple[str, ...] = ("/usr/local/bin", "/usr/bin", "/bin")

#: 케이던스가 PATH 에서 찾는 실행 파일 — `uv`(runner), `claude`(일간 판별의 구독 CLI).
PATH_EXECUTABLES: tuple[str, ...] = ("uv", "claude")


def job_path(which: Callable[[str], str | None] = shutil.which) -> tuple[str, list[str]]:
    """(PATH 값, 못 찾은 실행 파일). 만든 순간의 위치를 박는다 — cron 은 `$HOME` 을 펴지 않는다.

    찾은 실행 파일의 디렉터리를 `BASE_PATH` 앞에 중복 없이 붙인다 (POSIX 구분자).

    Args:
        which: 실행 파일 이름 → 경로(없으면 None). 테스트용 주입 지점.

    Returns:
        `(콜론으로 이은 PATH 값, 찾지 못한 실행 파일 이름 목록)`.
    """
    dirs: list[str] = []
    missing: list[str] = []
    for exe in PATH_EXECUTABLES:
        found = which(exe)
        if found is None:
            missing.append(exe)
            continue
        # cron·systemd 는 POSIX 전용이다 — 실행 중인 OS 의 구분자(`\\`)로 바꾸지 않는다.
        d = str(PurePosixPath(found).parent)
        if d not in dirs:
            dirs.append(d)
    dirs += [d for d in BASE_PATH if d not in dirs]
    return ":".join(dirs), missing


def _missing_lines(missing: list[str]) -> list[str]:
    """찾지 못한 실행 파일마다 무엇이 안 도는지 적은 주석 줄.

    Args:
        missing: 찾지 못한 실행 파일 이름.

    Returns:
        `# 경고: …` 줄 목록.
    """
    return [
        f"# 경고: `{exe}` 를 PATH 에서 찾지 못했다 — "
        + (
            "cron 이 msa 를 돌리지 못한다"
            if exe == "uv"
            else "일간 판별(research)이 skipped 로 남는다"
        )
        for exe in missing
    ]


def cron_lines(
    repo: Path | None = None,
    runner: str = "uv run",
    log_dir: str = "state/logs",
    which: Callable[[str], str | None] = shutil.which,
) -> str:
    """crontab 에 붙일 텍스트를 만든다. 설치는 하지 않는다.

    Args:
        repo: 저장소 루트 (`MSA_REPO`). None 이면 `REPO_ROOT`.
        runner: 명령 앞에 붙일 실행기.
        log_dir: 케이던스별 로그를 둘 디렉터리 (저장소 상대).
        which: 실행 파일 탐색 함수 (`job_path` 에 넘긴다).

    Returns:
        PATH·환경 줄과 케이던스별 cron 행.
    """
    root = repo or REPO_ROOT
    path, missing = job_path(which)
    L = [
        "# macro-sector-agent 케이던스 (docs/09 §1) — `msa ops schedule --print-cron` 이 만들었다.",
        "# 설치는 사람이 한다: crontab -e 에 붙여 넣는다.",
        "# 텔레그램은 MSA_TELEGRAM_TOKEN / MSA_TELEGRAM_CHAT_ID 가 둘 다 있을 때만 보낸다.",
        f"PATH={path}",
        *_missing_lines(missing),
        f"MSA_REPO={root}",
        "# MSA_TELEGRAM_TOKEN=...",
        "# MSA_TELEGRAM_CHAT_ID=...",
        "",
    ]
    for j in JOBS:
        L.append(f"# {j.cadence}: {j.note}")
        L.append(
            f'{j.when} cd "$MSA_REPO" && mkdir -p {log_dir} && {{ {j.command_chain(runner)}; }} '
            f">> {log_dir}/{j.cadence}.log 2>&1"
        )
        L.append("")
    return "\n".join(L)


def systemd_units(
    repo: Path | None = None,
    runner: str = "uv run",
    which: Callable[[str], str | None] = shutil.which,
) -> str:
    """systemd 타이머 텍스트 (cron 대신 쓸 때). OnCalendar 로 1~3일 + due 게이트는 동일.

    Args:
        repo: 저장소 루트 (`WorkingDirectory`). None 이면 `REPO_ROOT`.
        runner: 명령 앞에 붙일 실행기.
        which: 실행 파일 탐색 함수 (`job_path` 에 넘긴다).

    Returns:
        케이던스별 `.service`·`.timer` 블록 텍스트.
    """
    root = repo or REPO_ROOT
    path, missing = job_path(which)
    out: list[str] = [
        "# systemd --user 타이머. 각 블록을 "
        "~/.config/systemd/user/msa-<cadence>.{service,timer} 로 "
        "저장한다.",
        *_missing_lines(missing),
        "",
    ]
    for j in JOBS:
        out += [
            f"# --- msa-{j.cadence}.service",
            "[Unit]",
            f"Description=msa {j.cadence} — {j.note}",
            "",
            "[Service]",
            "Type=oneshot",
            f"WorkingDirectory={root}",
            # `-l` 로그인 셸은 배포판에 따라 `/etc/profile` 이 PATH 를 다시 정한다 —
            # `Environment=` 만으로는 덮일 수 있어 명령 안에서 export 한다.
            f"ExecStart=/bin/sh -lc 'export PATH={path}; {j.command_chain(runner)}'",
            "",
            f"# --- msa-{j.cadence}.timer",
            "[Unit]",
            f"Description=msa {j.cadence} timer",
            "",
            "[Timer]",
            f"OnCalendar={j.on_calendar}",
            "Persistent=true",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ]
    return "\n".join(out)
