# src/msa/data/edgar.py

SEC EDGAR XBRL `companyfacts` JSON 을 Sharadar 형 분기(ARQ) `fundamentals` 행으로 바꾸는 변환기와 `data.sec.gov` 클라이언트다. 무료 데이터 스토어 설계(`docs/28` §3.2·§8)의 재무 적재 부분이다.
변환(`quarterly_fundamentals`)은 순수 함수이고 네트워크는 `EdgarClient` 만 쓴다. 현재 src 의 파이프라인은 이 모듈을 부르지 않는다 — 호출자는 `scripts/trim_companyfacts.py`(`concepts`)와 테스트뿐이며, 적재기가 붙기 전 단계다(P2-2).

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `FIELDS` | `dict[열, FieldSpec(statement, role, expr)]` — `netinc`·`revenue`·`cor`·`opinc`·`taxexp`·`intexp`·`ncfo`·`capex`·`depamor`·`assets`·`equity`·`cashneq`·`intangibles` | 개념 사슬 | — | `concepts`, 같은 파일 |
| `C`·`First`·`Sum`·`Neg`·`Expr`·`first()`·`total()` | 사슬 표현식 | — | — | 같은 파일 |
| `LIABILITIES_CURRENT`·`CLASSIFIED`·`UNCLASSIFIED_DEBT` | 부채 사슬 | — | — | 같은 파일 |
| `SHARES_COVER`·`SHARES_WEIGHTED`·`FORMS`·`QUARTER_DAYS=(80,100)`·`CUMULATIVE_MAX_DAYS=380`·`ZERO_LABEL` | 상수 | — | — | 같은 파일 |
| `IngestReport` | dataclass(`zero_filled`·`underivable`·`missing`·`after_datekey` Counter, `collisions`, `non_usd`) | 조용히 버리거나 채운 것의 건수 | — | 테스트 |
| `FundamentalsResult` | dataclass(`rows, provenance, report, shares_asof`) | — | — | 테스트 |
| `concepts` | `() -> tuple[str, ...]` | 변환이 읽는 개념 전부 | — | `scripts/trim_companyfacts.py` |
| `quarterly_fundamentals` | `(payload, *, ticker) -> FundamentalsResult` | `calendardate` 오름차순 ARQ 행 + 행별 출처 + 리포트 | `KeyError`·`ValueError`(형이 틀린 JSON), `AssertionError` | `tests/test_edgar.py` |
| `split_adjust` | `(res, splits: Iterable[(date, float)]) -> list[dict]` | `sharesbas` 를 분할 소급 조정한 행 사본 | — | `tests/test_edgar.py` |
| `SEC_DATA_BASE`·`SEC_MIN_INTERVAL_S=0.125`·`SEC_UA_ENV="MSA_SEC_USER_AGENT"` | 상수 | — | — | 같은 파일, 테스트 |
| `SecUserAgentMissing` | `(RefusedInput)` | — | — | 테스트 |
| `EdgarError` | `(ProviderError)` | — | — | 같은 파일 |
| `sec_user_agent` | `() -> str` | 환경변수 값 | `SecUserAgentMissing`(없음·`@` 없음) | `EdgarClient` |
| `EdgarClient` | `(user_agent=None, *, timeout, transport, clock, sleep)` + `companyfacts(cik)`·`submissions(cik)` | JSON dict | `SecUserAgentMissing`, `EdgarError`(HTTP ≥400), httpx·JSON 예외 그대로 | `tests/test_edgar.py` |

## 데이터 흐름

- 입력: `companyfacts` JSON(`facts.{taxonomy}.{concept}.units.{unit}[] = {val, end, start?, filed, form, accn}`), 분할 이력 `(권리락일, 배수)`, 환경변수 `MSA_SEC_USER_AGENT`, 네트워크 `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`·`/submissions/…`.
- 변환:
  1. `_Facts`: 정기 보고서(`FORMS`)의 사실만. `USD` 단위의 `us-gaap` 은 `by_concept`, `shares` 단위(dei 포함)는 `shares`, 다른 통화의 us-gaap 이 있으면 `other_currency`.
  2. 기간 선택: `Assets`(시점) 말일 ∩ `NetIncomeLoss`/`ProfitLoss`(기간 80~380일) 말일. 가장 가까운 달력 분기말로 `calendardate` 를 정하고, 같은 분기에 둘이면 늦은 기간이 남는다(`collisions` 증가).
  3. `datekey` = 그 기간 말 `Assets` 가 **처음 공시된 날**(`_first_filed`).
  4. 열마다 사슬을 `datekey` 까지 공시된 사실만으로 평가(`_known(asof=datekey)`). 기간형은 80~100일 직접값 우선, 없으면 같은 시작일의 누적값끼리 뺀다(6M−3M, 9M−6M, 12M−9M). 값이 `datekey` 뒤에야 알려졌으면 NULL + `after_datekey`, 분기값을 못 만들면 NULL + `underivable`, 표가 있는데 구성 항목이 없으면 0 + `zero_filled`, 핵심 항목이 없으면 NULL + `missing`, 표 자체가 없으면 그 표의 열 전부 NULL.
  5. 부채: `LiabilitiesCurrent` 가 있으면 구분형(`debtc`·`debtnc`·`debt = 합`), 없으면 비구분형 `debt` 만.
  6. 파생: `ebit = netinc + taxexp + intexp`, `ebitda = ebit + depamor`, `fcf = ncfo + capex`(capex 음수), `invcap = debt + assets − intangibles − cashneq − liabilitiesc`(하나라도 NULL 이면 NULL).
  7. 주식 수: 그 분기 첫 공시(`primary.accn`)의 표지 `EntityCommonStockSharesOutstanding`, 없으면 3개월 가중평균 기본 주식 수. 분할 조정은 `split_adjust` 가 "센 날 < 권리락일" 이면 배수를 곱한다.
- 출력: 행 dict 목록(`ticker, calendardate, dimension="ARQ", datekey, …`), `(calendardate, 열) → 사용 개념` 출처, `IngestReport`, `calendardate → 주식 수를 센 날`.
- 단위: 달러(USD 사실만), 주식 수는 주.
- PIT: 사슬 평가와 값 선택 모두 `datekey` 시점에 공시돼 있던 사실만 쓴다. 같은 기간 값이 여러 공시에 있으면 처음 공시된 값(정정치 소급 금지).

## 불변식·규칙

- `CLAUDE.md` §1: "결과(§4 비교)를 보고 사슬·규칙을 바꾸지 않는다" — 머리말. 사슬 순서마다 대조 근거(`docs/28` §8.3·§8.5, AAPL·NVDA·KO)가 주석으로 붙는다.
- `CLAUDE.md` §2: `IngestReport` 가 0 으로 채운 칸·NULL 로 둔 칸·datekey 뒤에 알려진 칸·분기 충돌·비USD 를 센다. NULL 과 0 을 구분한다.
- PIT 규약(백테스트 경로): 첫 공시값과 datekey 컷.
- SEC 이용 규칙: 연락처가 담긴 User-Agent 필수(저장소가 남의 연락처를 기본값으로 두지 않는다), 초당 10건 미만(0.125초 간격).

## 심층 리뷰

- **버그 의심 (VERIFIED 논리, SUSPECTED 발생)** — `_shares` 의 표지 주식 수가 **같은 값의 다른 클래스를 하나로 합친다**: `cover = {(x.end, x.val) for x in … if x.accn == primary.accn}` 후 `sum(v for _, v in cover)`. 집합이 `(end, val)` 로 중복을 없애므로, 같은 기준일에 같은 수의 주식을 가진 두 클래스가 비차원 사실로 함께 있으면 한 클래스만 센다. 반대로 같은 공시에 기준일이 다른 같은 사실이 둘 있으면 **더해서** 두 배가 된다. `companyfacts` 는 차원(클래스 축) 사실을 빼고 주므로 실제 빈도는 낮을 수 있다. 다만 "클래스별 합" 과 "중복 제거" 를 같은 집합 연산으로 하는 것은 어느 쪽 의도로도 정확하지 않다 — 기준일이 하나인지 확인하고, 아니면 `IngestReport` 에 세는 편이 맞다.
- **위험 (VERIFIED)** — `non_usd` 는 USD 사실이 **하나도 없을 때만** 기록된다(`if not facts.by_concept: report.non_usd = facts.other_currency`). USD 와 다른 통화 사실이 섞인 회사(일부 외국 발행자)는 USD 사실만으로 행이 만들어지고 `non_usd=False` 로 남는다. 다른 통화로만 보고된 항목은 "개념 없음" 으로 0 이 채워질 수 있다(`component` 역할). `other_currency` 를 항상 리포트에 옮기면 보인다.
- **위험 (VERIFIED)** — 분기 충돌 시 버려지는 기간을 세기만 하고 어느 것인지 남기지 않는다(`report.collisions += 1`). 52/53주 회계연도 회사의 경계 분기에서 생기는데, 사람이 대조하려면 `(calendardate, 버린 end)` 목록이 필요하다.
- **위험 (VERIFIED)** — `EdgarClient` 는 HTTP 429·5xx 에 재시도가 없고, `r.json()` 디코드 오류와 httpx 네트워크 예외를 `EdgarError` 로 감싸지 않는다. 수천 CIK 를 도는 적재기에서는 한 건의 일시 오류가 전체를 중단시킬 수 있다. 적재기가 아직 없으므로 지금은 잠재 결함이다.
- **개선 (VERIFIED)** — `_Fact.days` 와 `quarterly_fundamentals` 는 `assert` 로 불변식을 확인한다(`assert self.start is not None`, `assert primary is not None`). `-O` 에서 사라진다. 두 곳 모두 앞선 필터로 성립이 보장되므로 실제 위험은 낮다.
- **개선 (VERIFIED)** — `duration` 의 누적값 차분은 `prev` 를 "같은 시작일, 끝이 현재보다 80~100일 앞" 으로 찾는다. 누적 사슬에 한 분기가 빠진 회사(예: 9M 만 있고 6M 이 없음)는 `underivable` 로 정직하게 NULL 이 되지만, 12M − 9M 에서 9M 자체가 6M+3M 차분으로만 만들 수 있는 경우는 재귀하지 않는다. 테스트 `test_cumulative_without_its_predecessor_is_null_not_zero` 가 NULL 쪽을 고정하므로 의도된 보수성으로 보인다.
- **좋은 점** — 사슬 평가 시점을 `datekey` 로 고정해 "나중에 생긴 개념을 소급해 고르는" look-ahead 를 막았다(`test_chain_picks_the_concept_known_at_datekey`). 행별 출처(`provenance`)에 쓴 개념을 남겨 Sharadar 와 차이가 날 때 추적할 수 있다. `clock`·`sleep`·`transport` 주입으로 요청 간격까지 오프라인 테스트된다.

## 테스트

- `tests/test_edgar.py`(26개) — AAPL·NVDA·KO 실픽스처 대조(분기값·4분기 = 연간 − 9개월·이자비용·달력 분기 매핑·리스 부채 제외·구성 합·무형자산 본문 줄·분할 조정), 합성 분기 파생, 정정치 미사용, datekey 뒤 값 NULL·집계, datekey 시점 개념 선택, capex 처분 수입 차감, 0 채움·NULL 구분, 표 부재, 비구분 재무상태표, 누적 차분·선행값 없음, 비USD, 분기 충돌, User-Agent 거부·전송·요청 간격.
- 공백: 같은 공시의 표지 주식 수가 여러 개인 경우, USD 와 다른 통화가 섞인 회사, HTTP 429·5xx·네트워크 오류를 보는 테스트가 없다.
