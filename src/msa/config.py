"""경로·키 설정. 전부 환경변수로 덮어쓸 수 있다 — 하드코딩된 절대경로는 없다.

| 환경변수 | 기본값 | 무엇 |
|---|---|---|
| `MSA_DUCKDB` | `~/data/us_micro.duckdb` | Sharadar 적재 DuckDB 스토어 (읽기 전용) |
| `MSA_SHARADAR_RAW` | `~/data/sharadar` | 벤더 벌크 CSV 원본 (스토어 검증의 대조군) |
| `MSA_STATE` | `<repo>/state` | 산출물 저장소. **다른 계층이 쓴다 — M1 은 읽지도 쓰지도 않는다** |
| `FRED_API_KEY` | 없음 | FRED 어댑터(L1 축 1 실물 참조·CPI). 없으면 `msa.data.fred` 가 던진다 |

`state/` 아래의 하위 경로는 전부 `Paths` 의 속성이다 (`paths().scans`·`paths().themes_yaml`·…).
계층 모듈이 `p.state / "scans"` 를 각자 만들면 디렉터리 이름이 한 곳에서 바뀔 때 조용히
갈라진다 — 이름은 여기 한 번만 적는다. 값(디렉터리·파일 이름)은 바꾸지 않았다.

환경변수 **이름** 전체의 목록과 타입 있는 스냅샷은 `msa.settings` 다(`docs/29`). 이 모듈은
가장 아래 계층이라 `msa.settings` 를 임포트하지 않는다 — 방향은 settings → config 하나뿐이다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from msa.errors import MsaError

# `src/msa/config.py` → 저장소 루트
REPO_ROOT = Path(__file__).resolve().parents[2]

#: 결정 저널 디렉터리 이름 (`<repo>/journal`, `CLAUDE.md` §6).
JOURNAL_DIRNAME = "journal"

#: 이 모듈이 읽는 환경변수 이름. 전체 목록은 `msa.settings.ENV_NAMES`.
ENV_DUCKDB = "MSA_DUCKDB"
ENV_SHARADAR_RAW = "MSA_SHARADAR_RAW"
ENV_STATE = "MSA_STATE"
ENV_FRED_API_KEY = "FRED_API_KEY"


def env_value(name: str, environ: Mapping[str, str] | None = None) -> str | None:
    """환경변수 하나를 **호출 시점에** 읽는다. 없거나 공백뿐이면 `None`, 있으면 앞뒤 공백을 걷는다.

    `environ` 을 주지 않으면 `os.environ` 이다 — 테스트의 `monkeypatch.setenv` 가 그대로 보인다.

    Args:
        name: 환경변수 이름.
        environ: 읽을 매핑. None 이면 `os.environ`.

    Returns:
        앞뒤 공백을 걷은 값, 또는 없거나 공백뿐이면 None.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    return env.get(name, "").strip() or None


def _env_path(name: str, default: Path, environ: Mapping[str, str] | None = None) -> Path:
    """환경변수 경로를 읽는다. 없거나 공백뿐이면 기본값.

    Args:
        name: 환경변수 이름.
        default: 변수가 비었을 때 쓸 경로.
        environ: 읽을 매핑. None 이면 `os.environ`.

    Returns:
        `~` 를 펼친 경로, 또는 `default`.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    raw = env.get(name)
    return default if raw is None or raw.strip() == "" else Path(raw).expanduser()


@dataclass(frozen=True)
class Paths:
    """데이터·산출물 경로 묶음. 하위 경로는 전부 속성으로 계산한다.

    Attributes:
        duckdb: Sharadar 적재 DuckDB 스토어 (`MSA_DUCKDB`, 읽기 전용).
        sharadar_raw: 벤더 벌크 CSV 원본 디렉터리 (`MSA_SHARADAR_RAW`).
        state: 산출물 루트 (`MSA_STATE`).
    """

    duckdb: Path
    sharadar_raw: Path
    state: Path

    # ---- state/ 아래 디렉터리 (산출물 루트) — `<date>/` 는 호출자가 붙인다

    @property
    def cache(self) -> Path:
        """L1 패널·재무·지표 parquet 과 ETF 벌크 사이드 캐시 (`state/cache/`)."""
        return self.state / "cache"

    @property
    def scans(self) -> Path:
        """L1 스캔 산출물 (`state/scans/<date>/`, `msa scan`)."""
        return self.state / "scans"

    @property
    def theses(self) -> Path:
        """L3 논지 YAML (`state/theses/`, `msa research`)."""
        return self.state / "theses"

    @property
    def picks(self) -> Path:
        """L4 종목 명단 산출물 (`state/picks/`, `msa picks`)."""
        return self.state / "picks"

    @property
    def portfolio(self) -> Path:
        """L5 포트폴리오 산출물 (`state/portfolio/<date>/`, `msa portfolio`)."""
        return self.state / "portfolio"

    @property
    def portfolio_inputs(self) -> Path:
        """L4·L3 → L5 입력 묶음 (`state/portfolio_inputs/<asof>/`, `msa portfolio-inputs`)."""
        return self.state / "portfolio_inputs"

    @property
    def checks(self) -> Path:
        """운영 점검 산출물 (`state/checks/`, `msa check`)."""
        return self.state / "checks"

    @property
    def runs(self) -> Path:
        """케이던스 실행 리포트 (`state/runs/<asof>/monthly-report.md`·`weekly-report.md`·
        `<cadence>-run.json`, `msa run monthly|weekly|daily` — 일간은 `daily-report.md`)."""
        return self.state / "runs"

    @property
    def balance(self) -> Path:
        """L3.5 수급 균형 조사 (`state/balance/<theme>.balance.yaml`, `msa balance`, `docs/26`).

        **트리아지 점수에 안 들어간다** — 사람이 읽는 논지다.
        """
        return self.state / "balance"

    @property
    def stock_notes(self) -> Path:
        """P3 종목 분석가 노트 (`state/stock_notes/<TICKER>.yaml`, `msa stock-notes`).

        트리아지 J 축의 종목 성분으로만 쓰인다 — 노트가 없으면 `J = J_theme` 이다.
        """
        return self.state / "stock_notes"

    @property
    def regime(self) -> Path:
        """주간 매크로 레짐 (`state/regime/<YYYY-Www>.yaml`, `msa regime`, `docs/25`).

        트리아지 R 축의 계수로만 쓰인다 — J·C·구획은 못 건드린다.
        """
        return self.state / "regime"

    @property
    def evidence_resolutions(self) -> Path:
        """증거 처리 대장 (`state/evidence_resolutions/<theme>.yaml`, `ops.resolutions`).

        사람이 원문을 열어 확인한 결과. append-only 라 `journal/` 과 같은 취급이다.
        """
        return self.state / "evidence_resolutions"

    @property
    def daily(self) -> Path:
        """일간 후보 다이제스트 (`state/daily/<asof>/digest.json`·`digest.md`, `msa run daily`)."""
        return self.state / "daily"

    @property
    def backtests_l1(self) -> Path:
        """L1 백테스트 산출물 (`state/backtests/l1/`, `msa backtest l1`)."""
        return self.state / "backtests" / "l1"

    @property
    def backtests_l4(self) -> Path:
        """L4 백테스트 (`state/backtests/l4/<store_end>/`, `docs/14` · `msa backtest l4`)."""
        return self.state / "backtests" / "l4"

    @property
    def backtests_l4_structures(self) -> Path:
        """L4 선정 구조 비교 (`state/backtests/l4-structures/<store_end>/`, `docs/15` ·
        `msa backtest l4-structures`). 특성 패널 캐시는 `backtests_l4` 것을 재사용한다."""
        return self.state / "backtests" / "l4-structures"

    @property
    def calibration(self) -> Path:
        """보정 기록 디렉터리 (`state/calibration/`)."""
        return self.state / "calibration"

    @property
    def physical(self) -> Path:
        """외부 실물 참조 시계열 캐시 루트 (`state/physical/`)."""
        return self.state / "physical"

    @property
    def fred_cache(self) -> Path:
        """`state/physical/fred/<SYMBOL>.csv` — L1 실물 참조(축 1)·CPI 캐시."""
        return self.physical / "fred"

    @property
    def manual_dir(self) -> Path:
        """`state/physical/manual/<SYMBOL>.csv` — 사람이 갱신하는 수동 시계열."""
        return self.physical / "manual"

    @property
    def cases_dir(self) -> Path:
        """케이스 스터디 디렉터리 (`state/cases/`) — L3 입력·L5 `cases.yaml` 의 위치."""
        return self.state / "cases"

    @property
    def cases(self) -> Path:
        """L5 케이스 스터디 표 (`state/cases/cases.yaml`)."""
        return self.cases_dir / "cases.yaml"

    @property
    def case_studies(self) -> Path:
        """케이스 스터디 **본문** 6건 (`docs/cases/*.md`) — L3 few-shot 의 출처.

        2026-10-05 까지 L3 는 `state/cases/*.md` 를 찾았는데 M6 는 본문을 `docs/cases/` 에
        썼다 — 로더가 늘 빈 튜플을 받아 "few-shot 없음" 으로 돌았다 (`docs/11` M7 미완 항목의
        실제 원인). 본문은 저장소에 커밋된 문서라 `state/` 가 아니라 `docs/` 가 맞다.
        `MSA_STATE` 를 옮겨도 이 경로는 저장소를 따른다.
        """
        return REPO_ROOT / "docs" / "cases"

    # ---- state/ 아래 파일

    @property
    def themes_yaml(self) -> Path:
        """테마 유니버스 정의 (`state/themes.yaml`, `docs/01`)."""
        return self.state / "themes.yaml"

    @property
    def positions(self) -> Path:
        """보유 포지션 원장 (`state/positions.yaml`)."""
        return self.state / "positions.yaml"

    @property
    def watchlist(self) -> Path:
        """관찰 명단 (`state/watchlist.yaml`)."""
        return self.state / "watchlist.yaml"

    @property
    def rejections(self) -> Path:
        """거절 기록 (`state/rejections.yaml`)."""
        return self.state / "rejections.yaml"

    @property
    def rejections_summary(self) -> Path:
        """거절 기록 요약 리포트 (`state/rejections-summary.md`)."""
        return self.state / "rejections-summary.md"

    # ---- 저장소 루트 아래

    @property
    def journal(self) -> Path:
        """결정 저널 (`<repo>/journal/`). `state/` 가 아니라 저장소 루트다 — 커밋되는 기록이다."""
        return REPO_ROOT / JOURNAL_DIRNAME


def paths(*, environ: Mapping[str, str] | None = None) -> Paths:
    """호출 시점의 환경변수를 읽는다 — 모듈 임포트 시점이 아니다.

    임포트 시점에 고정하면 테스트가 `monkeypatch.setenv` 로 경로를 갈아끼울 수 없다.
    `environ` 은 `msa.settings.load_settings` 가 넘기는 매핑이다(기본 `os.environ`).

    Args:
        environ: 읽을 매핑. None 이면 `os.environ`.

    Returns:
        `MSA_DUCKDB`·`MSA_SHARADAR_RAW`·`MSA_STATE` 를 반영한 `Paths`.
    """
    return Paths(
        duckdb=_env_path(ENV_DUCKDB, Path.home() / "data" / "us_micro.duckdb", environ),
        sharadar_raw=_env_path(ENV_SHARADAR_RAW, Path.home() / "data" / "sharadar", environ),
        state=_env_path(ENV_STATE, REPO_ROOT / "state", environ),
    )


def rel(path: Path | str) -> str:
    """리포트용 짧은 경로 — 저장소 루트 기준 상대 경로, 밖이면 절대 경로.

    산출물(thesis·리포트)에 절대 경로를 남기지 않기 위한 것이다. 구분자는 OS 와 무관하게 `/` 다 —
    산출물은 커밋되고 다른 기계에서 읽히므로 Windows 의 `\\` 가 섞이면 안 된다(#19).
    `C:/x/y` 도 Windows 에서 유효한 경로다.

    Args:
        path: 줄일 경로.

    Returns:
        `/` 구분자 경로 문자열.
    """
    p = Path(path)
    try:
        return p.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return p.as_posix()


class MissingApiKey(MsaError, RuntimeError):
    """키가 없을 때 조용히 건너뛰는 대신 던진다 (`CLAUDE.md` §2)."""


def fred_api_key() -> str:
    """`FRED_API_KEY` 환경변수를 읽는다.

    Returns:
        앞뒤 공백을 지운 키.

    Raises:
        MissingApiKey: 변수가 없거나 비었을 때.
    """
    key = env_value(ENV_FRED_API_KEY)
    if key is None:
        raise MissingApiKey(
            f"{ENV_FRED_API_KEY} 가 비어 있다. https://fred.stlouisfed.org/docs/api/api_key.html "
            "에서 무료 키를 받아 환경변수로 넣어라. "
            "키가 없으면 L1 축 1 의 FRED 실물 참조·CPI 는 data_missing 으로 남는다."
        )
    return key
