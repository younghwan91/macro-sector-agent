"""Edge cases for `msa.data.fred`: parsing, frequency boundaries, HTTP layer via MockTransport."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import httpx
import pytest

from msa.config import MissingApiKey
from msa.data.fred import (
    FRED_BASE,
    FredClient,
    FredError,
    LagMeasurement,
    Observation,
    detect_revision,
    infer_frequency,
    lag_days,
    parse_observations,
    parse_series_meta,
)

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> FredClient:
    """A FredClient whose HTTP goes to `handler` instead of the network."""
    c = FredClient(api_key="k")
    c._client.close()
    c._client = httpx.Client(base_url=FRED_BASE, transport=httpx.MockTransport(handler))
    return c


def _meta(freq: str = "M") -> dict[str, Any]:
    return {
        "seriess": [
            {
                "id": "X",
                "title": "t",
                "frequency_short": freq,
                "units_short": "u",
                "last_updated": "2026-08-15",
                "observation_end": "2026-07-01",
            }
        ]
    }


def _obs(rows: list[tuple[str, str]]) -> dict[str, Any]:
    return {"observations": [{"date": d, "value": v} for d, v in rows]}


MONTHLY = [("2026-05-01", "1.0"), ("2026-06-01", "2.0"), ("2026-07-01", "3.0")]


# ---------------------------------------------------------------- parsing


def test_blank_none_and_absent_values_are_missing() -> None:
    obs = parse_observations(
        {
            "observations": [
                {"date": "2026-01-01", "value": ""},
                {"date": "2026-01-02", "value": None},
                {"date": "2026-01-03"},  # fred.py:133 absent value defaults to "."
                {"date": "2026-01-04", "value": "-1.25"},
            ]
        }
    )
    assert [o.value for o in obs] == [None, None, None, -1.25]
    assert obs[3].date == date(2026, 1, 4)


def test_unparseable_value_is_not_silently_zero() -> None:
    with pytest.raises(ValueError):
        parse_observations(_obs([("2026-01-01", "abc")]))


def test_series_meta_without_seriess_key_says_no_error_message() -> None:
    with pytest.raises(FredError, match="없음"):
        parse_series_meta({})


def test_series_meta_uses_the_first_entry() -> None:
    payload = _meta("W")
    payload["seriess"].append({**payload["seriess"][0], "id": "SECOND"})
    assert parse_series_meta(payload).series_id == "X"


def test_lag_days_negative_when_observation_is_after_asof() -> None:
    assert lag_days(date(2026, 8, 25), date(2026, 8, 22)) == -3
    assert lag_days(date(2026, 8, 22), date(2026, 8, 22)) == 0


# ---------------------------------------------------------------- infer_frequency


@pytest.mark.parametrize(
    ("step", "expected"),
    [(4, "D"), (5, "W"), (10, "W"), (11, "M"), (45, "M"), (46, "Q"), (130, "Q"), (131, "A")],
)
def test_infer_frequency_boundaries(step: int, expected: str) -> None:
    start = date(2020, 1, 1)
    obs = [Observation(start + timedelta(days=step * i), 1.0) for i in range(5)]
    assert infer_frequency(obs) == expected


def test_infer_frequency_needs_three_points_and_sorts_dates() -> None:
    assert infer_frequency([]) == "unknown"
    two = [Observation(date(2026, 1, 1), 1.0), Observation(date(2026, 1, 2), 1.0)]
    assert infer_frequency(two) == "unknown"
    # unsorted input: gaps are computed after sorting -> 7-day gaps -> weekly
    three = [
        Observation(date(2026, 1, 15), 1.0),
        Observation(date(2026, 1, 1), 1.0),
        Observation(date(2026, 1, 8), 1.0),
    ]
    assert infer_frequency(three) == "W"


# ---------------------------------------------------------------- detect_revision


def test_detect_revision_tolerance_boundary() -> None:
    latest = [Observation(date(2026, 1, 1), 100.0000000001)]
    vintage = [Observation(date(2026, 1, 1), 100.0)]
    assert detect_revision(latest, vintage) == (False, "")  # |diff| ~ 1e-10 < 1e-9
    revised, note = detect_revision(latest, vintage, tolerance=0.0)
    assert revised and note.startswith("1건")


def test_detect_revision_counts_every_diff_but_cites_the_first() -> None:
    latest = [Observation(date(2026, 1, 1), 1.0), Observation(date(2026, 2, 1), 2.0)]
    vintage = [Observation(date(2026, 1, 1), 1.5), Observation(date(2026, 2, 1), 2.5)]
    revised, note = detect_revision(latest, vintage)
    assert revised
    assert note.startswith("2건")
    assert "2026-01-01" in note and "2026-02-01" not in note


def test_detect_revision_skips_missing_latest_values() -> None:
    latest = [Observation(date(2026, 1, 1), None)]
    vintage = [Observation(date(2026, 1, 1), 5.0)]
    assert detect_revision(latest, vintage) == (False, "")


# ---------------------------------------------------------------- LagMeasurement.row


@pytest.mark.parametrize(("revised", "word"), [(None, "미측정"), (True, "있음"), (False, "없음")])
def test_lag_row_names_revision_state(revised: bool | None, word: str) -> None:
    m = LagMeasurement("X", date(2026, 8, 22), date(2026, 7, 1), 52, "M", 1234, revised)
    row = m.row()
    assert f"개정 {word}" in row
    assert "1,234" in row and "52일" in row


# ---------------------------------------------------------------- HTTP layer


def test_client_without_key_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    with pytest.raises(MissingApiKey):
        FredClient()


def test_client_blank_key_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRED_API_KEY", "   ")
    with pytest.raises(MissingApiKey):
        FredClient()


def test_http_error_raises_fred_error() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server down")

    with _client(handler) as c, pytest.raises(FredError, match="500"):
        c.series_meta("X")


def test_requests_carry_key_and_json_format() -> None:
    seen: list[httpx.QueryParams] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.params)
        return httpx.Response(200, json=_obs(MONTHLY))

    with _client(handler) as c:
        c.observations("X", start=date(2026, 1, 1), end="2026-12-31")
    p = seen[0]
    assert p["api_key"] == "k" and p["file_type"] == "json" and p["series_id"] == "X"
    assert p["observation_start"] == "2026-01-01" and p["observation_end"] == "2026-12-31"
    assert "realtime_start" not in p


def test_observations_below_min_obs_raise_and_zero_min_allows_empty() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_obs([]))

    with _client(handler) as c:
        with pytest.raises(FredError, match="관측 0개"):
            c.observations("X")
        assert c.observations("X", min_obs=0) == []


def _routing(meta: dict[str, Any], latest: list[tuple[str, str]], vintage: Any = None) -> Handler:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/series/observations"):
            if "realtime_start" in req.url.params:
                return httpx.Response(200, json=_obs(vintage or []))
            return httpx.Response(200, json=_obs(latest))
        if req.url.path.endswith("/series"):
            return httpx.Response(200, json=meta)
        return httpx.Response(404, text=req.url.path)

    return handler


def test_measure_release_lag_without_vintage_leaves_revision_unknown() -> None:
    with _client(_routing(_meta("M"), MONTHLY)) as c:
        m = c.measure_release_lag("X", as_of=date(2026, 8, 22))
    assert m.latest_observation == date(2026, 7, 1)
    assert m.lag_days == 52
    assert m.frequency == "M" and m.n_observations == 3
    assert m.revised is None and m.revision_note == ""


def test_measure_release_lag_infers_frequency_when_meta_is_blank() -> None:
    with _client(_routing(_meta(""), MONTHLY)) as c:
        m = c.measure_release_lag("X", as_of=date(2026, 8, 22))
    assert m.frequency == "M"  # fred.py:297 falls back to infer_frequency


def test_measure_release_lag_with_vintage_detects_revision() -> None:
    old = [("2026-05-01", "0.9"), ("2026-06-01", "2.0")]
    with _client(_routing(_meta(), MONTHLY, old)) as c:
        m = c.measure_release_lag("X", as_of=date(2026, 8, 22), vintage_date="2026-07-15")
    assert m.revised is True and m.revision_note.startswith("1건")


def test_measure_all_with_empty_list_returns_empty() -> None:
    with _client(_routing(_meta(), MONTHLY)) as c:
        assert c.measure_all([], as_of=date(2026, 8, 22)) == []


def test_measure_all_raises_after_collecting_every_failure() -> None:
    good = _routing(_meta(), MONTHLY)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params.get("series_id") in ("BAD1", "BAD2"):
            return httpx.Response(500, text="no such series")
        return good(req)

    with _client(handler) as c, pytest.raises(FredError, match="2개 시리즈") as exc:
        c.measure_all(["BAD1", "OK", "BAD2"], as_of=date(2026, 8, 22))
    assert "BAD1" in str(exc.value) and "BAD2" in str(exc.value)
    assert "OK:" not in str(exc.value)
