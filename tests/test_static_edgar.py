"""Edge cases for `msa.data.edgar`: client errors, URL shape, empty payloads, split adjustment."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

import httpx
import pytest

from msa.data.edgar import (
    EdgarClient,
    EdgarError,
    FundamentalsResult,
    IngestReport,
    SecUserAgentMissing,
    _nearest_quarter_end,
    quarterly_fundamentals,
    sec_user_agent,
    split_adjust,
)
from msa.errors import ProviderError, RefusedInput

UA = "Jane Doe jane@example.com"


def _no_sleep(_s: float) -> None:
    raise AssertionError("must not sleep")


# ---------------------------------------------------------------- client


def test_http_error_raises_edgar_error_with_status() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with (
        EdgarClient(UA, transport=httpx.MockTransport(handler)) as c,
        pytest.raises(EdgarError, match="500") as exc,
    ):
        c.companyfacts(1)
    # edgar.py:580 EdgarError is a ProviderError -> CLI exit code 3
    assert isinstance(exc.value, ProviderError)
    assert exc.value.exit_code == 3
    assert "boom" in str(exc.value)


def test_not_found_is_also_an_error() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="nope")

    with (
        EdgarClient(UA, transport=httpx.MockTransport(handler)) as c,
        pytest.raises(EdgarError, match="404"),
    ):
        c.submissions(1)


def test_cik_is_zero_padded_to_ten_digits_in_both_endpoints() -> None:
    seen: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.host, req.url.path))
        return httpx.Response(200, json={})

    clock = itertools.count(0.0, 1.0)
    with EdgarClient(
        UA,
        transport=httpx.MockTransport(handler),
        clock=lambda: next(clock),
        sleep=_no_sleep,
    ) as c:
        c.companyfacts(320193)
        c.submissions(42)
    assert seen == [
        ("data.sec.gov", "/api/xbrl/companyfacts/CIK0000320193.json"),
        ("data.sec.gov", "/submissions/CIK0000000042.json"),
    ]


def test_no_sleep_when_enough_time_has_passed() -> None:
    # clock advances 1s per read, far above SEC_MIN_INTERVAL_S (0.125s)
    clock = itertools.count(0.0, 1.0)

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"facts": {}})

    with EdgarClient(
        UA,
        transport=httpx.MockTransport(handler),
        clock=lambda: next(clock),
        sleep=_no_sleep,
    ) as c:
        assert c.companyfacts(1) == {"facts": {}}
        assert c.companyfacts(1) == {"facts": {}}


def test_explicit_user_agent_skips_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MSA_SEC_USER_AGENT", raising=False)
    got: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        got.append(req.headers["User-Agent"])
        return httpx.Response(200, json={})

    with EdgarClient("Explicit x@example.org", transport=httpx.MockTransport(handler)) as c:
        c.companyfacts(1)
    assert got == ["Explicit x@example.org"]


def test_sec_user_agent_strips_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MSA_SEC_USER_AGENT", "  Jane jane@example.com  ")
    assert sec_user_agent() == "Jane jane@example.com"


def test_sec_user_agent_blank_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MSA_SEC_USER_AGENT", "   ")
    with pytest.raises(SecUserAgentMissing, match="MSA_SEC_USER_AGENT") as exc:
        sec_user_agent()
    assert isinstance(exc.value, RefusedInput) and exc.value.exit_code == 1


# ---------------------------------------------------------------- empty payloads


def _fact(**over: Any) -> dict[str, Any]:
    f: dict[str, Any] = {
        "val": 1.0,
        "end": "2024-03-31",
        "start": "2024-01-01",
        "filed": "2024-05-01",
        "form": "10-Q",
        "accn": "a",
    }
    f.update(over)
    return f


@pytest.mark.parametrize("payload", [{}, {"facts": {}}, {"facts": None}])
def test_empty_payload_yields_no_rows(payload: dict[str, Any]) -> None:
    res = quarterly_fundamentals(payload, ticker="X")
    assert res.rows == [] and res.provenance == {} and res.shares_asof == {}
    assert res.report.non_usd is False


def test_per_share_units_do_not_flag_non_usd() -> None:
    # edgar.py:312 units containing "/" (USD/shares) are not another currency
    units = {"USD/shares": [_fact()]}
    payload = {"facts": {"us-gaap": {"EarningsPerShareBasic": {"units": units}}}}
    res = quarterly_fundamentals(payload, ticker="X")
    assert res.rows == []
    assert res.report.non_usd is False


def test_non_periodic_forms_are_ignored() -> None:
    # edgar.py:306 only FORMS (10-Q/10-K...) are read; 8-K facts never make a row
    gaap = {
        "Assets": {"units": {"USD": [_fact(start=None, form="8-K")]}},
        "NetIncomeLoss": {"units": {"USD": [_fact(form="8-K")]}},
    }
    res = quarterly_fundamentals({"facts": {"us-gaap": gaap}}, ticker="X")
    assert res.rows == []


def test_shares_only_payload_yields_no_rows() -> None:
    shares = {"units": {"shares": [_fact(start=None, val=1e9)]}}
    payload = {"facts": {"dei": {"EntityCommonStockSharesOutstanding": shares}}}
    assert quarterly_fundamentals(payload, ticker="X").rows == []


def test_nearest_quarter_end_ties_go_to_the_earlier_quarter() -> None:
    # 2024-08-15 is 46 days from both 2024-06-30 and 2024-09-30 (edgar.py:389)
    assert _nearest_quarter_end(date(2024, 8, 15)) == date(2024, 6, 30)
    assert _nearest_quarter_end(date(2024, 1, 2)) == date(2023, 12, 31)
    assert _nearest_quarter_end(date(2024, 12, 28)) == date(2024, 12, 31)


# ---------------------------------------------------------------- split_adjust


Q1, Q2, Q3 = date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30)


def _res() -> FundamentalsResult:
    rows = [
        {"calendardate": Q1, "sharesbas": 1000.0},
        {"calendardate": Q2, "sharesbas": 100.0},
        {"calendardate": Q3, "sharesbas": None},
    ]
    asof = {Q1: date(2024, 4, 20), Q2: date(2024, 7, 20), Q3: date(2024, 10, 20)}
    return FundamentalsResult(rows, {}, IngestReport(), asof)


def test_reverse_split_scales_earlier_counts_down() -> None:
    res = _res()
    out = split_adjust(res, [(date(2024, 6, 1), 0.1)])
    assert out[0]["sharesbas"] == pytest.approx(100.0)
    assert out[1]["sharesbas"] == 100.0  # counted after the ex-date
    assert out[2]["sharesbas"] is None  # None stays None
    assert res.rows[0]["sharesbas"] == 1000.0  # input rows are not mutated


def test_count_on_the_ex_date_is_not_adjusted() -> None:
    # edgar.py:561 adjustment needs counted < ex (strict)
    out = split_adjust(_res(), [(date(2024, 4, 20), 10.0)])
    assert out[0]["sharesbas"] == 1000.0


def test_multiple_splits_compound() -> None:
    out = split_adjust(_res(), [(date(2024, 12, 1), 2.0), (date(2025, 1, 1), 3.0)])
    assert out[0]["sharesbas"] == pytest.approx(6000.0)
    assert out[1]["sharesbas"] == pytest.approx(600.0)


def test_no_splits_or_unknown_count_date_leaves_rows_equal() -> None:
    res = _res()
    assert split_adjust(res, []) == res.rows
    res.shares_asof.clear()
    assert split_adjust(res, [(date(2030, 1, 1), 10.0)]) == res.rows
