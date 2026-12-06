"""SEC EDGAR XBRL `companyfacts` → Sharadar 형 분기(ARQ) `fundamentals` 행.

무료 스토어(`docs/28`)의 재무 적재다. 규칙은 `docs/28` §3.2 와 그것을 고친 §8 에 있고,
여기 코드는 그 선언을 그대로 옮긴다 — 결과(§4 비교)를 보고 사슬·규칙을 바꾸지 않는다
(`CLAUDE.md` §1, `docs/28` §5).

변환(`quarterly_fundamentals`)은 순수 함수다: `companyfacts` JSON 하나 → 행 · 행별 출처 ·
적재 리포트. 네트워크는 `EdgarClient` 만 쓴다. SEC 는 연락처가 담긴 User-Agent 를 요구하고
초당 10건으로 제한한다 — `MSA_SEC_USER_AGENT` 가 없으면 시작하지 않는다(저장소가 남의
연락처를 기본값으로 두지 않는다).

## 규칙 요약 (전문은 `docs/28` §8)

- **분기화**: 기간 80~100일 사실이 3개월 값이다. 없으면 시작일이 같은 누적값끼리 뺀다
  (6개월 − 3개월, 9개월 − 6개월, 연간 − 9개월).
- **PIT**: 사슬은 `datekey` 까지 공시된 사실만으로 평가한다. 같은 기간 값이 여러 공시에 있으면
  처음 공시된 값. `datekey` = 그 기간 말 `Assets` 가 처음 공시된 날.
- **NULL 과 0**: 재무제표 단위로 없으면 그 표의 열은 NULL. 표가 있는데 구성 항목 개념이 그
  기간에 없으면 0 — 그렇게 채운 칸은 리포트가 센다. 핵심 항목과 분기값을 만들 수 없는 항목은 NULL.
- **파생**: `ebit = netinc + taxexp + intexp`, `ebitda = ebit + depamor`,
  `fcf = ncfo + capex`(capex 음수), `debt = debtc + debtnc`,
  `invcap = debt + assets − intangibles − cashneq − liabilitiesc`.
- **주식 수**: 공시 원문 그대로 만들고, 분할 소급 조정은 `split_adjust` 가 한다.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import httpx

from msa.errors import ProviderError, RefusedInput
from msa.settings import ENV_SEC_USER_AGENT, env_value

__all__ = [
    "FIELDS",
    "SEC_MIN_INTERVAL_S",
    "EdgarClient",
    "EdgarError",
    "FundamentalsResult",
    "IngestReport",
    "SecUserAgentMissing",
    "concepts",
    "quarterly_fundamentals",
    "split_adjust",
]

# ---------------------------------------------------------------- 개념 사슬


@dataclass(frozen=True)
class C:
    """us-gaap 개념 하나."""

    name: str


@dataclass(frozen=True)
class First:
    """앞에서부터 처음 값이 있는 것."""

    parts: tuple[Expr, ...]


@dataclass(frozen=True)
class Sum:
    """값이 있는 것만 더한다. 하나도 없으면 없음."""

    parts: tuple[Expr, ...]


@dataclass(frozen=True)
class Neg:
    """부호를 뒤집는다 — 현금 유출 개념(양수로 보고)을 Sharadar 의 음수 규약으로."""

    part: Expr


Expr = C | First | Sum | Neg


def first(*names: str | Expr) -> First:
    return First(tuple(C(n) if isinstance(n, str) else n for n in names))


def total(*names: str | Expr) -> Sum:
    return Sum(tuple(C(n) if isinstance(n, str) else n for n in names))


Statement = Literal["income", "cash", "balance"]
Role = Literal["key", "component"]


@dataclass(frozen=True)
class FieldSpec:
    """`fundamentals` 열 하나를 어디서 어떻게 읽는가.

    `key` 는 못 찾으면 NULL, `component` 는 그 표가 있으면 0 (`docs/28` §8.2).
    """

    statement: Statement
    role: Role
    expr: Expr


_DURATION: frozenset[Statement] = frozenset({"income", "cash"})

#: 열 → 사슬. 대조 근거는 `docs/28` §8.3 (AAPL·NVDA·KO 10-Q 와 Sharadar 값).
FIELDS: dict[str, FieldSpec] = {
    # 손익 — 표의 존재는 netinc 로 본다
    "netinc": FieldSpec("income", "key", first("NetIncomeLoss", "ProfitLoss")),
    "revenue": FieldSpec(
        "income",
        "key",
        first(
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet",
        ),
    ),
    "cor": FieldSpec(
        "income",
        "component",
        first("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices"),
    ),
    "opinc": FieldSpec("income", "key", first("OperatingIncomeLoss")),
    "taxexp": FieldSpec("income", "component", first("IncomeTaxExpenseBenefit")),
    "intexp": FieldSpec(
        "income",
        "component",
        first("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"),
    ),
    # 현금흐름 — 표의 존재는 ncfo 로 본다
    "ncfo": FieldSpec("cash", "key", first("NetCashProvidedByUsedInOperatingActivities")),
    # Sharadar capex = −(취득 − 처분 수입), 지출은 음수.
    # KO 2024-Q1·Q2 가 처분 수입을 빼야 맞는다 (§8.3)
    "capex": FieldSpec(
        "cash",
        "component",
        total(
            Neg(
                first(
                    "PaymentsToAcquirePropertyPlantAndEquipment",
                    "PaymentsToAcquireProductiveAssets",
                )
            ),
            first(
                "ProceedsFromSaleOfPropertyPlantAndEquipment", "ProceedsFromSaleOfProductiveAssets"
            ),
        ),
    ),
    "depamor": FieldSpec(
        "cash",
        "component",
        first(
            "DepreciationDepletionAndAmortization",
            "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization",
            "Depreciation",
        ),
    ),
    # 재무상태표 — 표의 존재는 assets 로 본다
    "assets": FieldSpec("balance", "key", first("Assets")),
    "equity": FieldSpec("balance", "key", first("StockholdersEquity")),
    "cashneq": FieldSpec(
        "balance",
        "key",
        first(
            "CashCashEquivalentsAndShortTermInvestments",
            "CashAndCashEquivalentsAtCarryingValue",
            "Cash",
        ),
    ),
    "intangibles": FieldSpec(
        "balance",
        "component",
        first(
            "IntangibleAssetsNetIncludingGoodwill",
            total(
                "Goodwill",
                first(
                    "IntangibleAssetsNetExcludingGoodwill",
                    total(
                        first(
                            "IndefiniteLivedIntangibleAssetsExcludingGoodwill",
                            total("IndefiniteLivedTrademarks", "IndefiniteLivedFranchiseRights"),
                        ),
                        # 본문 줄(Other…)이 주석 부분합(FiniteLived…)보다 앞 — KO 10-K 2022 (§8.5)
                        first("OtherIntangibleAssetsNet", "FiniteLivedIntangibleAssetsNet"),
                    ),
                ),
            ),
        ),
    ),
}

#: 유동/비유동 구분이 있는 재무상태표에서만 채운다 (`LiabilitiesCurrent` 가 있을 때).
LIABILITIES_CURRENT = first("LiabilitiesCurrent")
_SHORT_TERM = first("ShortTermBorrowings", "NotesAndLoansPayable", "CommercialPaper")
CLASSIFIED: dict[str, Expr] = {
    "debtc": first(
        "DebtCurrent",
        total(
            _SHORT_TERM,
            first("LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebtCurrent"),
        ),
    ),
    "debtnc": first("LongTermDebtAndCapitalLeaseObligations", "LongTermDebtNoncurrent"),
}
#: 구분 없는 재무상태표의 `debt` (은행·보험 등).
UNCLASSIFIED_DEBT: Expr = total(_SHORT_TERM, first("LongTermDebt"))

SHARES_COVER = "EntityCommonStockSharesOutstanding"  # dei, 표지
SHARES_WEIGHTED = "WeightedAverageNumberOfSharesOutstandingBasic"

#: 정기 보고서만 본다 — Sharadar `datekey` 도 10-Q·10-K 공시일이다.
FORMS = frozenset({"10-Q", "10-K", "10-Q/A", "10-K/A", "10-QT", "10-KT", "10-KT/A"})

#: 3개월로 보는 기간 길이(일). 13주 = 91일; 52/53주 회계연도의 분기는 84~98일이다.
QUARTER_DAYS = (80, 100)
#: 누적값으로 보는 최장 기간(일) — 53주 회계연도 371일을 품는다.
CUMULATIVE_MAX_DAYS = 380

ZERO_LABEL = "(0: 개념 없음)"

# ---------------------------------------------------------------- 결과


@dataclass
class IngestReport:
    """조용히 버리거나 채운 것을 센다 (`CLAUDE.md` §2)."""

    zero_filled: Counter[str] = field(default_factory=Counter)
    #: 개념은 그 기간에 보고됐는데 분기값을 만들 수 없었다(직전 누적이 없음 등) — 0 이 아니라 NULL
    underivable: Counter[str] = field(default_factory=Counter)
    missing: Counter[str] = field(default_factory=Counter)
    after_datekey: Counter[str] = field(default_factory=Counter)
    collisions: int = 0
    non_usd: bool = False


@dataclass
class FundamentalsResult:
    rows: list[dict[str, Any]]
    #: (calendardate, 열) → 쓴 개념 (`docs/28` §3.2 "어떤 개념을 썼는지 행마다 남긴다")
    provenance: dict[tuple[date, str], str]
    report: IngestReport
    #: calendardate → `sharesbas` 가 센 날(표지 기준일, 대체값이면 기간 말). 분할 조정의 기준이다.
    shares_asof: dict[date, date] = field(default_factory=dict)


# ---------------------------------------------------------------- 사실 색인


@dataclass(frozen=True)
class _Fact:
    val: float
    end: date
    start: date | None
    filed: date
    accn: str

    @property
    def days(self) -> int:
        assert self.start is not None
        return (self.end - self.start).days


#: (값, 공시일, 쓴 개념)
_Value = tuple[float, date, str]


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _first_filed(fs: Iterable[_Fact]) -> _Fact | None:
    return min(fs, key=lambda f: (f.filed, f.accn), default=None)


class _Facts:
    def __init__(self, payload: Mapping[str, Any]) -> None:
        self.by_concept: dict[str, list[_Fact]] = {}
        self.shares: dict[str, list[_Fact]] = {}
        self.other_currency = False
        for tax, concepts in (payload.get("facts") or {}).items():
            for name, body in concepts.items():
                for unit, fs in (body.get("units") or {}).items():
                    parsed = [
                        _Fact(
                            float(f["val"]),
                            _d(f["end"]),
                            _d(f["start"]) if f.get("start") else None,
                            _d(f["filed"]),
                            str(f.get("accn", "")),
                        )
                        for f in fs
                        if f.get("form") in FORMS
                    ]
                    if unit == "shares":
                        self.shares.setdefault(name, []).extend(parsed)
                    elif unit == "USD" and tax == "us-gaap":
                        self.by_concept.setdefault(name, []).extend(parsed)
                    elif tax == "us-gaap" and parsed and "/" not in unit:
                        self.other_currency = True

    def _known(self, name: str, asof: date | None) -> list[_Fact]:
        """`asof` 까지 공시된 사실만 — 사슬은 그 시점에 있던 개념 중에서 고른다."""
        return [x for x in self.by_concept.get(name, ()) if asof is None or x.filed <= asof]

    def mentions(self, expr: Expr, end: date) -> bool:
        """사슬의 어느 개념이든 이 기간 말로 보고된 적이 있는가 (기간 길이·공시일 무관)."""
        return any(x.end == end for n in _names(expr) for x in self.by_concept.get(n, ()))

    def instant(self, name: str, end: date, asof: date | None) -> _Value | None:
        f = _first_filed(x for x in self._known(name, asof) if x.start is None and x.end == end)
        return (f.val, f.filed, name) if f else None

    def duration(self, name: str, end: date, asof: date | None) -> _Value | None:
        fs = [x for x in self._known(name, asof) if x.start is not None]
        lo, hi = QUARTER_DAYS
        direct = _first_filed(x for x in fs if x.end == end and lo <= x.days <= hi)
        if direct:
            return direct.val, direct.filed, name
        cumulative = sorted(
            {x.start for x in fs if x.end == end and hi < x.days <= CUMULATIVE_MAX_DAYS},
            key=lambda s: (end - s).days if s else 0,
        )
        for start in cumulative:
            cur = _first_filed(x for x in fs if x.end == end and x.start == start)
            prev = _first_filed(
                x for x in fs if x.start == start and lo <= (end - x.end).days <= hi
            )
            if cur and prev:
                return cur.val - prev.val, max(cur.filed, prev.filed), name
        return None


def _names(expr: Expr) -> Iterable[str]:
    if isinstance(expr, C):
        yield expr.name
    elif isinstance(expr, Neg):
        yield from _names(expr.part)
    else:
        for p in expr.parts:
            yield from _names(p)


def concepts() -> tuple[str, ...]:
    """변환이 읽는 개념 전부 — 픽스처를 줄이는 `scripts/trim_companyfacts.py` 가 쓴다."""
    exprs: list[Expr] = [spec.expr for spec in FIELDS.values()]
    exprs += [LIABILITIES_CURRENT, *CLASSIFIED.values(), UNCLASSIFIED_DEBT]
    names = {n for e in exprs for n in _names(e)} | {SHARES_COVER, SHARES_WEIGHTED}
    return tuple(sorted(names))


def _eval(expr: Expr, get: Callable[[str], _Value | None]) -> _Value | None:
    if isinstance(expr, C):
        return get(expr.name)
    if isinstance(expr, Neg):
        v = _eval(expr.part, get)
        return None if v is None else (-v[0], v[1], f"−{v[2]}")
    if isinstance(expr, First):
        return next((v for v in (_eval(p, get) for p in expr.parts) if v is not None), None)
    vals = [v for v in (_eval(p, get) for p in expr.parts) if v is not None]
    if not vals:
        return None
    return (
        sum(v[0] for v in vals),
        max(v[1] for v in vals),
        "+".join(v[2] for v in vals),
    )


def _nearest_quarter_end(d: date) -> date:
    ends = [
        date(y, m, dd)
        for y in (d.year - 1, d.year, d.year + 1)
        for m, dd in ((3, 31), (6, 30), (9, 30), (12, 31))
    ]
    return min(ends, key=lambda q: (abs((q - d).days), q))


def _add(*xs: float | None) -> float | None:
    return None if any(x is None for x in xs) else float(sum(x for x in xs if x is not None))


# ---------------------------------------------------------------- 변환


def quarterly_fundamentals(payload: Mapping[str, Any], *, ticker: str) -> FundamentalsResult:
    """`companyfacts` JSON → ARQ 행. 행은 `calendardate` 오름차순."""
    facts = _Facts(payload)
    report = IngestReport()
    if not facts.by_concept:
        report.non_usd = facts.other_currency
        return FundamentalsResult([], {}, report)

    assets = [x for x in facts.by_concept.get("Assets", ()) if x.start is None]
    income_ends = {
        x.end
        for n in ("NetIncomeLoss", "ProfitLoss")
        for x in facts.by_concept.get(n, ())
        if x.start is not None and QUARTER_DAYS[0] <= x.days <= CUMULATIVE_MAX_DAYS
    }
    periods = sorted({x.end for x in assets} & income_ends)

    by_cal: dict[date, date] = {}
    for end in periods:  # 오름차순 — 같은 달력 분기면 늦은 기간이 남는다
        cal = _nearest_quarter_end(end)
        if cal in by_cal:
            report.collisions += 1
        by_cal[cal] = end

    rows: list[dict[str, Any]] = []
    provenance: dict[tuple[date, str], str] = {}
    shares_asof: dict[date, date] = {}
    for cal, end in sorted(by_cal.items()):
        primary = _first_filed(x for x in assets if x.end == end)
        assert primary is not None
        row, src, counted = _quarter_row(facts, end, primary, report)
        rows.append({"ticker": ticker, "calendardate": cal, "dimension": "ARQ", **row})
        provenance.update({(cal, k): v for k, v in src.items()})
        if counted is not None:
            shares_asof[cal] = counted
    return FundamentalsResult(rows, provenance, report, shares_asof)


def _quarter_row(
    facts: _Facts, end: date, primary: _Fact, report: IngestReport
) -> tuple[dict[str, Any], dict[str, str], date | None]:
    datekey = primary.filed
    out: dict[str, Any] = {"datekey": datekey}
    src: dict[str, str] = {}

    def lookup(statement: Statement, asof: date | None) -> Callable[[str], _Value | None]:
        if statement in _DURATION:
            return lambda n: facts.duration(n, end, asof)
        return lambda n: facts.instant(n, end, asof)

    def read(name: str, expr: Expr, statement: Statement) -> tuple[float | None, bool]:
        """(`datekey` 에 알 수 있던 값, 개념을 찾았는가).

        뒤에야 알려진 값과 분기값을 만들 수 없는 값은 NULL 로 세고, 찾은 것으로 본다
        (0 으로 채우지 않는다).
        """
        v = _eval(expr, lookup(statement, datekey))
        if v is not None:
            src[name] = v[2]
            return v[0], True
        later = _eval(expr, lookup(statement, None))
        if later is None:
            if facts.mentions(expr, end):
                report.underivable[name] += 1
                src[name] = "(분기값 못 만듦)"
                return None, True
            return None, False
        report.after_datekey[name] += 1
        src[name] = f"{later[2]} (공시 {later[1]} > datekey)"
        return None, True

    raw: dict[str, tuple[float | None, bool]] = {
        name: read(name, spec.expr, spec.statement) for name, spec in FIELDS.items()
    }
    present = {
        "income": raw["netinc"][0] is not None,
        "cash": raw["ncfo"][0] is not None,
        "balance": raw["assets"][0] is not None,
    }

    def settle(name: str, role: Role, statement: Statement, val: float | None, found: bool) -> None:
        if not present[statement]:
            out[name] = None
            src.pop(name, None)
            return
        if found or role == "key":
            if not found:
                report.missing[name] += 1
            out[name] = val
            return
        report.zero_filled[name] += 1
        src[name] = ZERO_LABEL
        out[name] = 0.0

    for name, spec in FIELDS.items():
        val, found = raw[name]
        settle(name, spec.role, spec.statement, val, found)

    # 재무상태표 — 구분 여부에 따라 부채 열이 달라진다
    liab, classified = read("liabilitiesc", LIABILITIES_CURRENT, "balance")
    if present["balance"] and classified:
        out["liabilitiesc"] = liab
        for name, expr in CLASSIFIED.items():
            settle(name, "component", "balance", *read(name, expr, "balance"))
        out["debt"] = _add(out["debtc"], out["debtnc"])
    else:
        out["liabilitiesc"] = out["debtc"] = out["debtnc"] = None
        src.pop("liabilitiesc", None)
        if present["balance"]:
            settle("debt", "component", "balance", *read("debt", UNCLASSIFIED_DEBT, "balance"))
        else:
            out["debt"] = None

    out["sharesbas"], counted = _shares(facts, end, primary, src, report)

    out["ebit"] = _add(out["netinc"], out["taxexp"], out["intexp"])
    out["ebitda"] = _add(out["ebit"], out["depamor"])
    out["fcf"] = _add(out["ncfo"], out["capex"])
    neg = [None if out[k] is None else -out[k] for k in ("intangibles", "cashneq", "liabilitiesc")]
    out["invcap"] = _add(out["debt"], out["assets"], *neg)
    return out, src, counted


def _shares(
    facts: _Facts, end: date, primary: _Fact, src: dict[str, str], report: IngestReport
) -> tuple[float | None, date | None]:
    """(주식 수, 센 날). 그 분기 첫 공시의 표지 주식 수 → 없으면 3개월 가중평균 기본 주식 수.

    공시 원문 그대로다 — 분할 조정은 `split_adjust` 가 한다.
    """
    cover = {(x.end, x.val) for x in facts.shares.get(SHARES_COVER, ()) if x.accn == primary.accn}
    if cover:
        src["sharesbas"] = SHARES_COVER
        return float(sum(v for _, v in cover)), max(d for d, _ in cover)
    lo, hi = QUARTER_DAYS
    w = _first_filed(
        x
        for x in facts.shares.get(SHARES_WEIGHTED, ())
        if x.start is not None and x.end == end and lo <= x.days <= hi
    )
    if w is not None and w.filed <= primary.filed:
        src["sharesbas"] = SHARES_WEIGHTED
        return w.val, end
    report.missing["sharesbas"] += 1
    return None, None


def split_adjust(
    res: FundamentalsResult, splits: Iterable[tuple[date, float]]
) -> list[dict[str, Any]]:
    """`sharesbas` 를 분할 소급 조정한 행 사본. Sharadar 와 같은 뜻이다 (`docs/28` §8.5).

    `splits` 는 (권리락일, 배수) — 10:1 분할이면 10.0, 1:10 병합이면 0.1. 주식 수를 센 날
    (`res.shares_asof`)이 권리락일보다 앞이면 배수를 곱한다. 분할 이력은 가격 공급자가 준다.
    """
    events = list(splits)
    out: list[dict[str, Any]] = []
    for row in res.rows:
        r = dict(row)
        counted = res.shares_asof.get(r["calendardate"])
        if r.get("sharesbas") is not None and counted is not None:
            for ex, ratio in events:
                if counted < ex:
                    r["sharesbas"] *= ratio
        out.append(r)
    return out


# ---------------------------------------------------------------- SEC 클라이언트

SEC_DATA_BASE = "https://data.sec.gov"
#: 요청 간 최소 간격(초). SEC 상한은 초당 10건이다("Accessing EDGAR Data").
#: 그 아래(초당 8건)로 둔다.
SEC_MIN_INTERVAL_S = 0.125
#: 이름은 `msa.settings` 에 있다. 기존 임포트 경로를 지키는 별칭이다.
SEC_UA_ENV = ENV_SEC_USER_AGENT


class SecUserAgentMissing(RefusedInput):
    """SEC 가 요구하는 연락처 User-Agent 가 없다 — 적재를 시작하지 않는다."""


class EdgarError(ProviderError):
    """SEC 가 쓸 수 있는 응답을 주지 않았다."""


def sec_user_agent() -> str:
    ua = env_value(SEC_UA_ENV)
    if ua is None:
        raise SecUserAgentMissing(
            f"{SEC_UA_ENV} 가 없다. SEC 는 요청에 이름과 연락 이메일을 요구한다 — "
            f'예: export {SEC_UA_ENV}="Jane Doe jane@example.com" (docs/28 §3)'
        )
    if "@" not in ua:
        raise SecUserAgentMissing(
            f"{SEC_UA_ENV}={ua!r} 에 연락 이메일이 없다. "
            "SEC 는 이름과 이메일을 요구한다 (docs/28 §3)"
        )
    return ua


class EdgarClient:
    """`data.sec.gov` 클라이언트. User-Agent 가 없으면 생성 시점에 던지고, 요청 간격을 지킨다."""

    def __init__(
        self,
        user_agent: str | None = None,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        ua = user_agent if user_agent is not None else sec_user_agent()
        self._client = httpx.Client(
            base_url=SEC_DATA_BASE,
            timeout=timeout,
            headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"},
            transport=transport,
        )
        self._clock, self._sleep = clock, sleep
        self._last: float | None = None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> EdgarClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _get(self, path: str) -> dict[str, Any]:
        if self._last is not None:
            wait = SEC_MIN_INTERVAL_S - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()
        r = self._client.get(path)
        if r.status_code >= 400:
            raise EdgarError(f"SEC {path} {r.status_code}: {r.text[:200]}")
        payload: dict[str, Any] = r.json()
        return payload

    def companyfacts(self, cik: int) -> dict[str, Any]:
        return self._get(f"/api/xbrl/companyfacts/CIK{cik:010d}.json")

    def submissions(self, cik: int) -> dict[str, Any]:
        return self._get(f"/submissions/CIK{cik:010d}.json")
