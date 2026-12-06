"""FRED 어댑터 — L1 이 쓰는 시리즈만 (`docs/08-data-contract.md` §3).

## 무엇을 받는가

L1 축 1(단위 수요, `docs/04` 축 1)의 **실물 참조**(`state/themes.yaml` 의
`physical_ref.source == fred`)와 `dd_real`·실질화에 쓰는 **CPI**(`CPIAUCSL`) — 이 둘뿐이다.
목록은 `l1_series()` 가 테마 정본에서 푼다; 고정 상수는 `L1_SERIES = ("CPIAUCSL",)` 하나다.

L2 거시 DAG 의 드라이버 24종(`DRIVER_SERIES`·`ALL_SERIES`)은 **2026-08-23 L2 제거와 함께 없어졌다**
(`docs/13-design-question-l2-macro.md` §9 · `journal/2026-08-23-l2-removed.md`). 그 목록은
`docs/archive/macro-dag.yaml` 에 기록으로만 남아 있다.

## 발표 지연 실측

`measure_release_lag()` 가 각 시리즈의 최신 관측일과 기준일의 차이를 잰다.
**개정 여부는 FRED 본 API 로는 알 수 없다** — 같은 관측일의 값이 시간에 따라 바뀌었는지는
ALFRED(vintage) 가 답한다. 그래서 `measure_release_lag(vintage_date=…)` 가 ALFRED
`realtime_start`/`realtime_end` 를 쓴다.

## 키 없으면 던진다

`FRED_API_KEY` 가 없으면 `MissingApiKey`. 조용히 건너뛰면 축 1 이 `data_missing` 인 이유가
"키 없음" 인지 "시리즈 없음" 인지 구별되지 않는다 (`CLAUDE.md` §2) — L1 은 그 예외를 받아
상태(`data_missing` + 사유)로 적는다 (`l1/physical.load_fred_series`).

## 네트워크 없이 테스트되는 부분

응답 파싱(`parse_observations`)·지연 계산(`lag_days`)·주기 추론(`infer_frequency`)은
전부 순수 함수다. HTTP 를 타는 것은 `FredClient` 뿐이다.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx

from msa.config import fred_api_key
from msa.errors import MsaError

log = logging.getLogger(__name__)

FRED_BASE = "https://api.stlouisfed.org/fred"

#: L1 이 테마와 무관하게 항상 쓰는 FRED 시리즈 — CPI(`CPIAUCSL`, `dd_real`·`nominal` 참조의 실질화).
#: `msa.l1.physical.CPI_SERIES` 와 같은 값이다 (임포트 순환을 피하려고 여기 한 번 더 적는다).
L1_SERIES: tuple[str, ...] = ("CPIAUCSL",)


def l1_series(themes: Iterable[Any] | None = None) -> tuple[str, ...]:
    """L1 이 쓰는 FRED 시리즈 전부 — `L1_SERIES` + 테마 `physical_ref.source == "fred"` 심볼.

    `themes` 가 None 이면 `state/themes.yaml` 을 읽는다 (`msa.themes.load_themes`). 테마 정본을
    읽지 못하면 예외를 그대로 올린다 — 축 1 시리즈가 조용히 빠진 목록을 돌려주지 않는다.

    Args:
        themes: 테마 객체들(`physical_ref` 속성을 본다). None 이면 테마 정본을 읽는다.

    Returns:
        `L1_SERIES` 가 앞에 오고 테마 심볼이 뒤따르는 시리즈 id 튜플. 중복은 첫 등장만
        남긴다.
    """
    if themes is None:
        from msa.themes import load_themes

        themes = load_themes()
    refs = [
        str(t.physical_ref.symbol)
        for t in themes
        if getattr(t, "physical_ref", None) is not None and t.physical_ref.source == "fred"
    ]
    return tuple(dict.fromkeys([*L1_SERIES, *refs]))


class FredError(MsaError, RuntimeError):
    """FRED 응답이 비었거나 HTTP 오류이거나 관측이 기대보다 적을 때."""

    pass


@dataclass(frozen=True)
class Observation:
    """FRED 관측 한 행.

    Attributes:
        date: 관측일.
        value: 관측값. FRED 결측(`"."`)은 None 으로 남긴다.
    """

    date: date
    value: float | None


@dataclass(frozen=True)
class SeriesMeta:
    """`/series` 응답의 관심 필드.

    Attributes:
        series_id: FRED 시리즈 id.
        title: 시리즈 이름.
        frequency: 주기 약어(`frequency_short`, 예: `M`).
        units: 단위 약어(`units_short`).
        last_updated: FRED 가 준 마지막 갱신 시각 문자열 그대로.
        observation_end: 최신 관측일.
    """

    series_id: str
    title: str
    frequency: str
    units: str
    last_updated: str
    observation_end: date


@dataclass(frozen=True)
class LagMeasurement:
    """§3 표의 `발표지연`·`개정` 열을 채울 실측 결과.

    Attributes:
        series_id: FRED 시리즈 id.
        as_of: 지연을 잰 기준일.
        latest_observation: 최신 관측일.
        lag_days: 기준일 빼기 최신 관측일 (일).
        frequency: 메타의 주기, 비면 관측 간격으로 추정한 주기.
        n_observations: 받은 관측 개수.
        revised: 빈티지 대조로 본 개정 여부. 빈티지를 받지 않았으면 None(미측정).
        revision_note: 개정 건수와 첫 예시. 개정이 없거나 미측정이면 빈 문자열.
    """

    series_id: str
    as_of: date
    latest_observation: date
    lag_days: int
    frequency: str
    n_observations: int
    revised: bool | None = None
    revision_note: str = ""

    def row(self) -> str:
        """실측 결과를 사람이 읽는 한 줄로 만든다.

        Returns:
            최신관측·지연·주기·관측 수·개정(있음/없음/미측정)을 담은 문자열.
        """
        rev = "미측정" if self.revised is None else ("있음" if self.revised else "없음")
        return (
            f"{self.series_id:<14} 최신관측 {self.latest_observation} · "
            f"지연 {self.lag_days:>4}일 · 주기 {self.frequency} · "
            f"관측 {self.n_observations:,}개 · 개정 {rev} {self.revision_note}"
        )


# ---------------------------------------------------------------- 순수 함수


def parse_observations(payload: Mapping[str, Any]) -> list[Observation]:
    """`/series/observations` 응답 → `Observation` 목록.

    FRED 는 결측을 `"."` 로 준다. 이것을 0.0 으로 읽으면 국면 판정이 조용히 틀어지므로
    `None` 으로 남긴다. 응답에 `observations` 키가 없으면 던진다 — 빈 목록을 반환하면
    "데이터가 없다" 와 "요청이 틀렸다" 가 구별되지 않는다.

    Args:
        payload: `/series/observations` JSON 응답.

    Returns:
        응답 순서대로의 `Observation` 목록. 결측은 `value=None`.

    Raises:
        FredError: 응답에 `observations` 키가 없을 때.
    """
    if "observations" not in payload:
        raise FredError(
            f"FRED 응답에 observations 가 없다. 키: {sorted(payload)} · "
            f"error: {payload.get('error_message', '(없음)')}"
        )
    out: list[Observation] = []
    for row in payload["observations"]:
        raw = row.get("value", ".")
        value = None if raw in (".", "", None) else float(raw)
        out.append(Observation(date=_as_date(row["date"]), value=value))
    return out


def parse_series_meta(payload: Mapping[str, Any]) -> SeriesMeta:
    """`/series` 응답 → `SeriesMeta` (첫 시리즈만).

    Args:
        payload: `/series` JSON 응답.

    Returns:
        `seriess` 첫 항목의 관심 필드.

    Raises:
        FredError: `seriess` 가 없거나 비었을 때.
    """
    seriess = payload.get("seriess")
    if not seriess:
        raise FredError(
            f"FRED `/series` 응답이 비었다. error: {payload.get('error_message', '(없음)')}"
        )
    s = seriess[0]
    return SeriesMeta(
        series_id=s["id"],
        title=s["title"],
        frequency=s["frequency_short"],
        units=s["units_short"],
        last_updated=s["last_updated"],
        observation_end=_as_date(s["observation_end"]),
    )


def lag_days(latest_observation: date, as_of: date) -> int:
    """발표 지연 = 기준일 빼기 최신 관측일 (일).

    엄밀히는 "관측 시점과 그 값을 볼 수 있게 된 시점의 차이" 이고, 이 계산은
    **최신 관측이 오늘 이미 발표돼 있다는 가정** 위에 있다. 월간 시리즈에서는
    이 값이 최대 한 주기만큼 과대평가된다.

    Args:
        latest_observation: 최신 관측일.
        as_of: 기준일.

    Returns:
        지연 일수. 관측일이 기준일보다 뒤면 음수다.
    """
    return (as_of - latest_observation).days


def infer_frequency(observations: Sequence[Observation]) -> str:
    """관측 간격의 중앙값으로 주기를 추정한다. 메타의 `frequency` 와 대조용.

    Args:
        observations: 관측 목록. 순서는 상관없다(날짜로 정렬한다).

    Returns:
        `D`·`W`·`M`·`Q`·`A` 중 하나. 관측이 3개 미만이면 `unknown`.
    """
    if len(observations) < 3:
        return "unknown"
    dates = sorted(o.date for o in observations)
    gaps = sorted((dates[i + 1] - dates[i]).days for i in range(len(dates) - 1))
    med = gaps[len(gaps) // 2]
    if med <= 4:
        return "D"
    if med <= 10:
        return "W"
    if med <= 45:
        return "M"
    if med <= 130:
        return "Q"
    return "A"


def detect_revision(
    original: Sequence[Observation],
    vintage: Sequence[Observation],
    *,
    tolerance: float = 1e-9,
) -> tuple[bool, str]:
    """같은 관측일의 값이 최신본과 과거 빈티지에서 다른지 본다.

    다르면 개정이 있다는 뜻이다 (`CPIAUCSL` 은 계절조정 개정이 있다 — `docs/08` §3 각주).

    Args:
        original: 최신본 관측.
        vintage: 과거 빈티지 관측. 최신본에 없는 날짜나 결측 값은 건너뛴다.
        tolerance: 같은 값으로 볼 절대 차이의 상한.

    Returns:
        (개정 여부, 설명). 설명은 개정 건수와 첫 예시이고, 개정이 없으면 빈 문자열.
    """
    latest = {o.date: o.value for o in original}
    diffs = 0
    first = ""
    for obs in vintage:
        cur = latest.get(obs.date)
        if cur is None or obs.value is None:
            continue
        if abs(cur - obs.value) > tolerance:
            diffs += 1
            if not first:
                first = f"(예: {obs.date} {obs.value} → {cur})"
    return diffs > 0, (f"{diffs}건 {first}" if diffs else "")


def _as_date(s: str) -> date:
    """`YYYY-MM-DD` 문자열을 날짜로 바꾼다.

    Args:
        s: `YYYY-MM-DD` 형식 문자열.

    Returns:
        해당 날짜.
    """
    return datetime.strptime(s, "%Y-%m-%d").date()


# ---------------------------------------------------------------- HTTP 계층


class FredClient:
    """FRED REST 클라이언트. 키가 없으면 생성 시점에 던진다."""

    def __init__(self, api_key: str | None = None, *, timeout: float = 30.0) -> None:
        """키를 정하고 HTTP 클라이언트를 연다.

        Args:
            api_key: FRED API 키. None 이면 환경변수 `FRED_API_KEY` 를 읽는다.
            timeout: HTTP 타임아웃 (초).

        Raises:
            MissingApiKey: `api_key` 가 None 이고 `FRED_API_KEY` 도 비었을 때.
        """
        self.api_key = api_key if api_key is not None else fred_api_key()
        self._client = httpx.Client(timeout=timeout, base_url=FRED_BASE)

    def close(self) -> None:
        """HTTP 클라이언트를 닫는다."""
        self._client.close()

    def __enter__(self) -> FredClient:
        """컨텍스트 매니저 진입 — 자기 자신을 돌려준다.

        Returns:
            이 클라이언트.
        """
        return self

    def __exit__(self, *exc: object) -> None:
        """컨텍스트 매니저 종료 — 클라이언트를 닫는다. 예외는 삼키지 않는다.

        Args:
            *exc: 예외 타입·값·트레이스백 (쓰지 않는다).
        """
        self.close()

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        """키와 `file_type=json` 을 붙여 GET 하고 JSON 을 돌려준다.

        Args:
            path: `FRED_BASE` 아래 경로 (예: `/series`).
            **params: 쿼리 파라미터.

        Returns:
            파싱한 JSON 응답.

        Raises:
            FredError: HTTP 상태가 400 이상일 때.
        """
        params.update(api_key=self.api_key, file_type="json")
        r = self._client.get(path, params=params)
        if r.status_code >= 400:
            raise FredError(f"FRED {path} {r.status_code}: {r.text[:300]}")
        payload: dict[str, Any] = r.json()
        return payload

    def series_meta(self, series_id: str) -> SeriesMeta:
        """`/series` 메타를 받는다.

        Args:
            series_id: FRED 시리즈 id.

        Returns:
            시리즈 메타.

        Raises:
            FredError: HTTP 오류이거나 응답이 비었을 때.
        """
        return parse_series_meta(self._get("/series", series_id=series_id))

    def observations(
        self,
        series_id: str,
        *,
        start: date | str | None = None,
        end: date | str | None = None,
        realtime: tuple[str, str] | None = None,
        min_obs: int = 1,
    ) -> list[Observation]:
        """관측치. `min_obs` 미만이면 던진다 — 조용한 절단 금지 (`CLAUDE.md` §2).

        `realtime` 은 ALFRED 빈티지 조회용 `(realtime_start, realtime_end)` 다.
        지정하면 **그 시점에 보였던 값**을 받는다.

        Args:
            series_id: FRED 시리즈 id.
            start: 관측 시작일 (`observation_start`). None 이면 지정하지 않는다.
            end: 관측 종료일 (`observation_end`). None 이면 지정하지 않는다.
            realtime: ALFRED `(realtime_start, realtime_end)`. None 이면 최신본.
            min_obs: 받아야 할 최소 관측 수.

        Returns:
            관측 목록.

        Raises:
            FredError: HTTP 오류, 응답에 `observations` 가 없을 때, 관측이 `min_obs`
                미만일 때.
        """
        params: dict[str, Any] = {"series_id": series_id}
        if start is not None:
            params["observation_start"] = str(start)
        if end is not None:
            params["observation_end"] = str(end)
        if realtime is not None:
            params["realtime_start"], params["realtime_end"] = realtime
        obs = parse_observations(self._get("/series/observations", **params))
        if len(obs) < min_obs:
            raise FredError(
                f"{series_id}: 관측 {len(obs)}개 — 최소 {min_obs}개를 기대했다. "
                "시리즈 id 나 기간 조건을 확인해라."
            )
        return obs

    def measure_release_lag(
        self,
        series_id: str,
        *,
        as_of: date | None = None,
        vintage_date: str | None = None,
    ) -> LagMeasurement:
        """§3 표의 `발표지연`·`개정` 열 재료를 한 시리즈에 대해 만든다.

        `vintage_date` 를 주면 그 시점 빈티지를 한 번 더 받아 개정 여부까지 판정한다
        (ALFRED). 주지 않으면 `revised=None` — **모른다는 사실을 값으로 남긴다.**

        Args:
            series_id: FRED 시리즈 id.
            as_of: 지연을 잴 기준일. None 이면 오늘.
            vintage_date: ALFRED 빈티지 날짜(`YYYY-MM-DD`). None 이면 개정을 재지 않는다.

        Returns:
            한 시리즈의 실측 결과.

        Raises:
            FredError: 메타·관측 조회가 실패하거나 관측이 하나도 없을 때.
        """
        today = as_of or date.today()
        meta = self.series_meta(series_id)
        obs = self.observations(series_id, min_obs=1)
        latest = max(o.date for o in obs)
        revised: bool | None = None
        note = ""
        if vintage_date is not None:
            old = self.observations(series_id, realtime=(vintage_date, vintage_date), min_obs=0)
            revised, note = detect_revision(obs, old)
        return LagMeasurement(
            series_id=series_id,
            as_of=today,
            latest_observation=latest,
            lag_days=lag_days(latest, today),
            frequency=meta.frequency or infer_frequency(obs),
            n_observations=len(obs),
            revised=revised,
            revision_note=note,
        )

    def measure_all(
        self,
        series: Iterable[str] | None = None,
        *,
        as_of: date | None = None,
        vintage_date: str | None = None,
    ) -> list[LagMeasurement]:
        """시리즈 목록 실측 (기본 = `l1_series()`). 실패한 시리즈는 **삼키지 않고 예외로 올린다.**

        존재하지 않는 시리즈를 조용히 건너뛰면 `docs/08` §3 표의 그 행이 영원히 안 채워진다.

        Args:
            series: 실측할 시리즈 id. None 이면 `l1_series()`.
            as_of: 지연을 잴 기준일. None 이면 오늘.
            vintage_date: ALFRED 빈티지 날짜. None 이면 개정을 재지 않는다.

        Returns:
            시리즈 순서대로의 실측 결과.

        Raises:
            FredError: 한 시리즈라도 실측이 실패했을 때 (실패 전부를 모아 한 번에).
        """
        if series is None:
            series = l1_series()
        out: list[LagMeasurement] = []
        failures: list[str] = []
        for sid in series:
            try:
                out.append(self.measure_release_lag(sid, as_of=as_of, vintage_date=vintage_date))
            except FredError as e:
                failures.append(f"{sid}: {e}")
        if failures:
            raise FredError(
                f"{len(failures)}개 시리즈 실측 실패 — 표의 해당 행은 채워지지 않았다:\n  "
                + "\n  ".join(failures)
            )
        return out
