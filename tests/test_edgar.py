"""EDGAR `companyfacts` → Sharadar 형 분기(ARQ) 행 — `docs/28` §3.2 · §8.

실제 공시를 줄인 픽스처(`tests/fixtures/edgar/`)로 만든 행을 동결 Sharadar 스토어의 같은 행 값과
대조한다. 기대값은 Sharadar 값을 숫자 그대로 적었다(백만 달러 × 1e6). 다른 값을 기대하는 곳은
`docs/28` §8.3 · §8.5 에 적은 알고도 두는 차이다.

합성 사실로는 규칙 하나씩을 본다: 처음 공시된 값 · `datekey` 이후 값은 NULL · 표 단위 NULL 과
항목 0 · 0 으로 채운 칸 세기 · 구분 없는 재무상태표 · 통화 · 달력 분기 충돌.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from msa.data.edgar import (
    SEC_MIN_INTERVAL_S,
    EdgarClient,
    SecUserAgentMissing,
    quarterly_fundamentals,
    split_adjust,
)

FIX = Path(__file__).parent / "fixtures" / "edgar"
M = 1e6


def _facts(cik: str) -> dict[str, Any]:
    return json.loads((FIX / f"companyfacts_CIK{cik}.json").read_text(encoding="utf-8"))


def _row(cik: str, cal: date) -> dict[str, Any]:
    res = quarterly_fundamentals(_facts(cik), ticker="X")
    rows = [r for r in res.rows if r["calendardate"] == cal]
    assert len(rows) == 1, [r["calendardate"] for r in res.rows]
    return rows[0]


def _assert_row(row: dict[str, Any], expected: dict[str, float | None]) -> None:
    got = {k: row.get(k) for k in expected}
    assert got == pytest.approx(expected), {k: (got[k], v) for k, v in expected.items()}


# ---------------------------------------------------------------- 실제 공시 = Sharadar


def test_apple_q3_fy2024_matches_sharadar() -> None:
    row = _row("0000320193", date(2024, 6, 30))  # 기간 말 2024-06-29
    assert row["datekey"] == date(2024, 8, 2)
    assert row["dimension"] == "ARQ"
    _assert_row(
        row,
        {
            "revenue": 85777 * M,
            "cor": 46099 * M,
            "opinc": 25352 * M,
            "netinc": 21448 * M,
            "taxexp": 4046 * M,
            "intexp": 0.0,  # FY2024 부터 이자비용을 따로 적지 않는다 — 표가 있으니 0
            "ebit": 25494 * M,
            "depamor": 2850 * M,
            "ebitda": 28344 * M,
            "ncfo": 28858 * M,  # 9개월 − 6개월
            "capex": -2151 * M,
            "fcf": 26707 * M,
            "cashneq": 25565 * M,
            "debtc": 15108 * M,
            "debtnc": 86196 * M,
            "debt": 101304 * M,
            "intangibles": 0.0,
            "liabilitiesc": 131624 * M,
            "assets": 331612 * M,
            "equity": 66708 * M,
            "invcap": 275727 * M,
            "sharesbas": 15204137000.0,  # 표지의 2024-07-19 기준 주식 수
        },
    )


def test_apple_fourth_quarter_is_annual_minus_nine_months() -> None:
    row = _row("0000320193", date(2023, 9, 30))
    assert row["datekey"] == date(2023, 11, 3)
    _assert_row(
        row,
        {
            "revenue": 89498 * M,
            "netinc": 22956 * M,
            "intexp": 1002 * M,
            "ebit": 28000 * M,
            "ebitda": 30653 * M,
            "ncfo": 21598 * M,
            "capex": -2163 * M,
            "debt": 111088 * M,
            "invcap": 288398 * M,
            "sharesbas": 15552752000.0,
        },
    )


def test_apple_q3_fy2023_has_interest_expense() -> None:
    row = _row("0000320193", date(2023, 6, 30))
    assert row["datekey"] == date(2023, 8, 4)
    _assert_row(
        row,
        {"intexp": 998 * M, "ebit": 23731 * M, "ebitda": 26783 * M, "invcap": 290947 * M},
    )


def test_nvidia_period_maps_to_nearest_calendar_quarter() -> None:
    row = _row("0001045810", date(2024, 6, 30))  # 기간 말 2024-07-28
    assert row["datekey"] == date(2024, 8, 28)
    _assert_row(
        row,
        {
            "revenue": 30040 * M,
            "opinc": 18642 * M,
            "netinc": 16599 * M,
            "intexp": 61 * M,
            "ebit": 19275 * M,
            "ebitda": 19708 * M,
            "ncfo": 14488 * M,
            "capex": -977 * M,
            "cashneq": 8563 * M,
            "debtc": 0.0,
            "intangibles": 5574 * M,  # Goodwill + IntangibleAssetsNetExcludingGoodwill
            "liabilitiesc": 13969 * M,
            "equity": 58157 * M,
            "sharesbas": 24530 * M,
        },
    )


def test_nvidia_operating_leases_stay_out_of_debt() -> None:
    """알고도 두는 차이 (`docs/28` §8.3).

    Sharadar 는 본문의 운용리스 1,304 를 `debtnc` 에 넣어 9,765 다.
    """
    row = _row("0001045810", date(2024, 6, 30))
    _assert_row(
        row,
        {"debtnc": 8461 * M, "debt": 8461 * M, "invcap": (66886 - 1304) * M},
    )


def test_coca_cola_sums_components_sharadar_sums() -> None:
    row = _row("0000021344", date(2024, 6, 30))
    assert row["datekey"] == date(2024, 7, 29)
    _assert_row(
        row,
        {
            "revenue": 12363 * M,
            "cor": 4812 * M,
            "ebit": 3456 * M,
            "ebitda": 3725 * M,
            "ncfo": 3585 * M,
            "capex": -415 * M,
            "fcf": 3170 * M,
            "cashneq": 17399 * M,  # 현금 + 단기투자 합계 개념
            "debtc": 5732 * M,  # NotesAndLoansPayable + 유동성 장기부채
            "debtnc": 38085 * M,
            "intangibles": 32305 * M,  # 영업권 + 상표 + 기타
            "invcap": 66052 * M,
        },
    )


def test_coca_cola_year_end_uses_the_face_line_for_other_intangibles() -> None:
    """KO 10-K 2022: 본문 '기타 무형자산' 635 = `OtherIntangibleAssetsNet`.

    유한 460 + 기타 비한정 175 다. `FiniteLivedIntangibleAssetsNet` 은 주석의 부분합이라 뒤에 둔다
    (`docs/28` §8.5).
    """
    row = _row("0000021344", date(2022, 12, 31))
    _assert_row(row, {"intangibles": 33631 * M, "invcap": 67995 * M})


def test_capex_only_in_a_custom_concept_at_datekey_is_null() -> None:
    """NVDA FY2023 10-Q 의 capex 는 `companyfacts` 에 없다(자체 확장 개념).

    1년 뒤 공시에서야 us-gaap 로 나온다. Sharadar 는 −509 를 갖지만 그 시점의 `companyfacts` 로는
    알 수 없다 — NULL 이고 센다.
    """
    res = quarterly_fundamentals(_facts("0001045810"), ticker="NVDA")
    row = next(r for r in res.rows if r["calendardate"] == date(2022, 12, 31))
    assert row["capex"] is None and row["fcf"] is None
    assert res.report.after_datekey["capex"] >= 1


def test_nvidia_shares_are_split_adjusted_like_sharadar() -> None:
    """Sharadar `sharesbas` 는 분할을 소급 조정한다.

    NVDA 2022-09-30 은 24,600(백만), 공시 원문은 2,460. 조정하지 않으면 2024-06 의 10:1 분할이
    L4 `dilution_3y` 에 10배 희석으로 보인다.
    """
    res = quarterly_fundamentals(_facts("0001045810"), ticker="NVDA")
    before = {r["calendardate"]: r["sharesbas"] for r in res.rows}
    rows = split_adjust(res, [(date(2024, 6, 10), 10.0)])
    after = {r["calendardate"]: r["sharesbas"] for r in rows}
    assert before[date(2022, 9, 30)] == pytest.approx(2460 * M, rel=1e-3)
    assert after[date(2022, 9, 30)] == pytest.approx(24600 * M, rel=1e-3)
    assert after[date(2024, 6, 30)] == before[date(2024, 6, 30)]  # 분할 뒤 표지 수는 그대로
    assert before[date(2022, 9, 30)] == pytest.approx(2460 * M, rel=1e-3)  # 입력은 건드리지 않는다


def test_each_row_records_the_concepts_it_used() -> None:
    res = quarterly_fundamentals(_facts("0000320193"), ticker="AAPL")
    src = res.provenance[(date(2024, 6, 30), "debtc")]
    assert src == "CommercialPaper+LongTermDebtCurrent"
    assert res.provenance[(date(2024, 6, 30), "intexp")] == "(0: 개념 없음)"


# ---------------------------------------------------------------- 합성 사실로 규칙 하나씩


def _f(
    val: float, end: str, *, start: str | None = None, filed: str, form: str = "10-Q"
) -> dict[str, Any]:
    f: dict[str, Any] = {"end": end, "val": val, "filed": filed, "form": form, "accn": f"a-{filed}"}
    if start:
        f["start"] = start
    return f


def _company(concepts: dict[str, list[dict[str, Any]]], *, unit: str = "USD") -> dict[str, Any]:
    gaap: dict[str, Any] = {}
    dei: dict[str, Any] = {}
    for c, fs in concepts.items():
        if c == "EntityCommonStockSharesOutstanding":
            dei[c] = {"units": {"shares": fs}}
        else:
            gaap[c] = {"units": {unit: fs}}
    return {"cik": 1, "entityName": "Synthetic", "facts": {"us-gaap": gaap, "dei": dei}}


def _quarter(**extra: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """2024-03-31 로 끝나는 3개월, 2024-05-01 공시. 손익·현금흐름·재무상태표가 다 있다."""
    s, e, d = "2024-01-01", "2024-03-31", "2024-05-01"
    base = {
        "Revenues": [_f(100, e, start=s, filed=d)],
        "NetIncomeLoss": [_f(10, e, start=s, filed=d)],
        "IncomeTaxExpenseBenefit": [_f(3, e, start=s, filed=d)],
        "InterestExpense": [_f(2, e, start=s, filed=d)],
        "OperatingIncomeLoss": [_f(15, e, start=s, filed=d)],
        "NetCashProvidedByUsedInOperatingActivities": [_f(20, e, start=s, filed=d)],
        "PaymentsToAcquirePropertyPlantAndEquipment": [_f(5, e, start=s, filed=d)],
        "DepreciationDepletionAndAmortization": [_f(4, e, start=s, filed=d)],
        "Assets": [_f(1000, e, filed=d)],
        "StockholdersEquity": [_f(400, e, filed=d)],
        "CashAndCashEquivalentsAtCarryingValue": [_f(50, e, filed=d)],
        "LiabilitiesCurrent": [_f(200, e, filed=d)],
        "LongTermDebtNoncurrent": [_f(300, e, filed=d)],
        "EntityCommonStockSharesOutstanding": [_f(7, "2024-04-20", filed=d)],
    }
    base.update(extra)
    return base


def _only(concepts: dict[str, list[dict[str, Any]]]) -> Any:
    res = quarterly_fundamentals(_company(concepts), ticker="SYN")
    assert len(res.rows) == 1
    return res, res.rows[0]


def test_synthetic_quarter_derives_like_sharadar() -> None:
    _, row = _only(_quarter())
    assert row["calendardate"] == date(2024, 3, 31)
    assert row["datekey"] == date(2024, 5, 1)
    assert row["ebit"] == 15  # 10 + 3 + 2
    assert row["ebitda"] == 19
    assert row["capex"] == -5
    assert row["fcf"] == 15
    assert row["debtc"] == 0 and row["debt"] == 300
    assert row["invcap"] == 300 + 1000 - 0 - 50 - 200
    assert row["sharesbas"] == 7


def test_restated_value_in_a_later_filing_is_not_used() -> None:
    s, e = "2024-01-01", "2024-03-31"
    later = _f(999, e, start=s, filed="2025-05-01")
    q = _quarter(Revenues=[later, _f(100, e, start=s, filed="2024-05-01")])
    _, row = _only(q)
    assert row["revenue"] == 100


def test_value_first_known_after_datekey_is_null_and_counted() -> None:
    """3개월 매출이 다음 해 공시의 비교 열에서야 처음 나온다 — `datekey` 에는 알 수 없었다."""
    q = _quarter(Revenues=[_f(100, "2024-03-31", start="2024-01-01", filed="2025-05-01")])
    res, row = _only(q)
    assert row["revenue"] is None
    assert res.report.after_datekey["revenue"] == 1


def test_chain_picks_the_concept_known_at_datekey() -> None:
    """사슬은 `datekey` 에 공시돼 있던 개념 중에서 고른다.

    KO 2024-Q2 의 실제 모양: 그 분기 10-Q 는 `InterestExpenseNonoperating` 로 적었고, 다음 해
    공시가 같은 분기를 `InterestExpense` 로 다시 적었다. 사슬을 먼저 고르고 PIT 를 나중에 걸면
    값이 통째로 NULL 이 된다.
    """
    s, e = "2024-01-01", "2024-03-31"
    q = _quarter(
        InterestExpense=[_f(2, e, start=s, filed="2025-05-01")],
        InterestExpenseNonoperating=[_f(2, e, start=s, filed="2024-05-01")],
    )
    res, row = _only(q)
    assert row["intexp"] == 2
    assert res.provenance[(date(2024, 3, 31), "intexp")] == "InterestExpenseNonoperating"
    assert not res.report.after_datekey


def test_capex_is_net_of_disposal_proceeds() -> None:
    """Sharadar capex = −(취득 − 처분 수입).

    KO 2024-Q2: −((792 − 21) − (370 − 14)) = −415 (`docs/28` §8.3).
    """
    q = _quarter(
        ProceedsFromSaleOfPropertyPlantAndEquipment=[
            _f(1, "2024-03-31", start="2024-01-01", filed="2024-05-01")
        ]
    )
    _, row = _only(q)
    assert row["capex"] == -4
    assert row["fcf"] == 16


def test_missing_item_in_present_statement_is_zero_and_counted() -> None:
    q = _quarter()
    del q["InterestExpense"]
    res, row = _only(q)
    assert row["intexp"] == 0
    assert row["ebit"] == 13
    assert res.report.zero_filled["intexp"] == 1


def test_missing_key_item_is_null_not_zero() -> None:
    q = _quarter()
    del q["Revenues"]
    res, row = _only(q)
    assert row["revenue"] is None
    assert res.report.missing["revenue"] == 1


def test_missing_statement_leaves_its_items_null() -> None:
    q = _quarter()
    del q["NetCashProvidedByUsedInOperatingActivities"]
    _, row = _only(q)
    assert row["ncfo"] is None
    assert row["capex"] is None and row["depamor"] is None
    assert row["fcf"] is None and row["ebitda"] is None
    assert row["netinc"] == 10  # 다른 표는 그대로


def test_unclassified_balance_sheet() -> None:
    q = _quarter(
        LongTermDebt=[_f(80, "2024-03-31", filed="2024-05-01")],
        ShortTermBorrowings=[_f(20, "2024-03-31", filed="2024-05-01")],
    )
    del q["LiabilitiesCurrent"]
    del q["LongTermDebtNoncurrent"]
    _, row = _only(q)
    assert row["liabilitiesc"] is None
    assert row["debtc"] is None and row["debtnc"] is None
    assert row["debt"] == 100
    assert row["invcap"] is None


def test_cumulative_facts_are_differenced() -> None:
    """6개월 누적 − 3개월 = 2분기. 직전 누적이 없으면 그 분기는 NULL."""
    s = "2024-01-01"
    q = _quarter(
        NetCashProvidedByUsedInOperatingActivities=[
            _f(20, "2024-03-31", start=s, filed="2024-05-01"),
            _f(50, "2024-06-30", start=s, filed="2024-08-01"),
        ],
        Assets=[
            _f(1000, "2024-03-31", filed="2024-05-01"),
            _f(1100, "2024-06-30", filed="2024-08-01"),
        ],
        NetIncomeLoss=[
            _f(10, "2024-03-31", start=s, filed="2024-05-01"),
            _f(25, "2024-06-30", start="2024-04-01", filed="2024-08-01"),
        ],
    )
    res = quarterly_fundamentals(_company(q), ticker="SYN")
    q2 = next(r for r in res.rows if r["calendardate"] == date(2024, 6, 30))
    assert q2["ncfo"] == 30
    assert q2["datekey"] == date(2024, 8, 1)
    assert q2["netinc"] == 25


def test_cumulative_without_its_predecessor_is_null_not_zero() -> None:
    """개념은 보고됐는데 분기값을 만들 수 없다.

    '보고하지 않은 항목(0)' 이 아니라 모르는 값(NULL)이다.
    """
    q = _quarter(
        PaymentsToAcquirePropertyPlantAndEquipment=[
            _f(9, "2024-03-31", start="2023-10-01", filed="2024-05-01")
        ]
    )
    res, row = _only(q)
    assert row["capex"] is None
    assert res.report.underivable["capex"] == 1
    assert "capex" not in res.report.zero_filled


def test_non_usd_company_yields_no_rows_and_is_counted() -> None:
    res = quarterly_fundamentals(_company(_quarter(), unit="EUR"), ticker="SYN")
    assert res.rows == []
    assert res.report.non_usd


def test_two_periods_in_one_calendar_quarter_keep_the_later_and_count() -> None:
    q = _quarter()
    q["Assets"].append(_f(900, "2024-02-15", filed="2024-04-01"))
    q["NetIncomeLoss"].append(_f(5, "2024-02-15", start="2023-11-16", filed="2024-04-01"))
    res = quarterly_fundamentals(_company(q), ticker="SYN")
    assert [r["calendardate"] for r in res.rows] == [date(2024, 3, 31)]
    assert res.rows[0]["assets"] == 1000
    assert res.report.collisions == 1


# ---------------------------------------------------------------- SEC 클라이언트


def test_client_refuses_without_contact_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MSA_SEC_USER_AGENT", raising=False)
    with pytest.raises(SecUserAgentMissing, match="MSA_SEC_USER_AGENT"):
        EdgarClient()


def test_client_refuses_user_agent_without_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MSA_SEC_USER_AGENT", "just-a-name")
    with pytest.raises(SecUserAgentMissing, match="이메일"):
        EdgarClient()


def test_client_sends_user_agent_and_paces_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MSA_SEC_USER_AGENT", "Jane Doe jane@example.com")
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers["User-Agent"])
        return httpx.Response(200, json={"cik": 320193, "facts": {}})

    now = [0.0]
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    with EdgarClient(
        transport=httpx.MockTransport(handler), clock=lambda: now[0], sleep=sleep
    ) as c:
        c.companyfacts(320193)
        c.companyfacts(320193)
    assert seen == ["Jane Doe jane@example.com"] * 2
    assert slept == [pytest.approx(SEC_MIN_INTERVAL_S)]
    assert 1 / SEC_MIN_INTERVAL_S < 10  # SEC 상한(초당 10건) 아래
