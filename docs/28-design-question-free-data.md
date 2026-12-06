# 28 · 무료 데이터로 만든 스토어가 오늘의 스캔 경로를 맡을 수 있는가 — 사전 등록

> **지위: 사전 등록이다. 결과가 아니다.** 구성 규칙·비교 지표·합격 기준·결과별 조치를 **적재와 비교를 돌리기 전에**
> 못박는다. 형식은 `docs/12` §4 · `docs/17` 과 같다 — 적은 뒤에 돌리고, 돌린 뒤에 이 절들을 고치지 않는다.
> 고칠 것이 생기면 새 절을 덧붙인다.

작성 2026-12-06. 계획: `docs/superpowers/plans/2026-12-06-accessibility-roadmap.md` P2.

## 1. 왜 이 질문인가

스캔·명단·일일 실행은 Sharadar(유료) 벌크로 만든 DuckDB 스토어에서만 돈다. 외부 사용자는 그 스토어를 만들 수
없고, 저자의 스토어도 2026-09-14 구독 해지 뒤 2026-09-10 에서 멈췄다. 무료 데이터로 같은 스키마의 스토어를 만들면
둘 다 풀린다. 이 문서는 **그 스토어를 어떻게 만들지**와 **그것이 Sharadar 스토어를 대신할 만한지 무엇으로 판정할지**를
정한다.

**대상은 오늘의 스캔 경로뿐이다.** 백테스트 경로(`docs/10` §2)는 폐지 종목과 전 구간 PIT 가 필요하고, 무료
소스로는 폐지 종목 가격을 얻을 수 없다(§3.5). 그래서 무료 스토어로는 백테스트를 **코드가 거부한다**(§3.6).

## 2. 이미 정해진 것 (2026-12-06 사용자 결정)

| 항목 | 결정 | 근거 |
|---|---|---|
| 재무 | SEC EDGAR XBRL `companyfacts` (키 없음) | 값마다 `filed`(공시일)가 있어 `datekey` 를 PIT 로 채울 수 있다. 실측: Apple `companyfacts` 의 `Revenues` 항목에 `"filed": "2018-11-05"` |
| 업종 코드 | EDGAR `submissions` 의 `sic` | 실측: Apple `"sic": "3571"` |
| 가격 기본 | yfinance (키 없음) | 이력이 길고 ETF 를 포함한다. 비공식·개인 용도 |
| 가격 대체 | Alpaca 무료(Basic) (키 필요) | 공식 API. "Historical data timeframe: Since 2016", "Historical API calls: 200 / min" (docs.alpaca.markets, 2026-11-24 판) |
| 쓰지 않음 | Tiingo 무료 | "Unique Symbols per Month 500", "Internal Use Only" — 종목 약 6,000개를 감당하지 못한다 |
| 공개 페이지 | 실제 데이터 페이지 보류, 합성 데모만 | 무료 가격 데이터의 약관이 개인 용도로 제한된다 |

## 3. 스토어 구성 규칙

계약은 `src/msa/data/schema.py` 의 `STORE_SCHEMA` 다. 무료 스토어는 같은 테이블·컬럼·타입·단위(달러)로 만든다.

**SEC 접속에는 연락처가 담긴 User-Agent 가 필요하다.** SEC 는 요청 헤더에 이름과 연락 이메일을 적으라고 하고, 사용자당 초당
10건으로 제한한다(sec.gov "Accessing EDGAR Data"). 2026-12-06 실측: 연락처 없는 일반 User-Agent 로 `data.sec.gov` 의
`submissions`·`companyfacts` 는 200 이었지만 `www.sec.gov/files/company_tickers_exchange.json` 은 403
("Request Rate Threshold Exceeded") 이었다. 그래서 적재는 사용자가 `MSA_SEC_USER_AGENT`(예: `"Jane Doe jane@example.com"`)를
설정해야 돈다 — 없으면 적재가 시작 전에 멈추고 `msa doctor` 가 알려 준다. 저장소는 기본값을 두지 않는다(남의 연락처로 요청하지 않는다).
요청 간격은 초당 10건 아래로 고정한다.

### 3.1 `tickers`

- 원천: SEC `company_tickers_exchange.json` (CIK·이름·티커·거래소). 미국 주 거래소(NYSE·Nasdaq·NYSE American 계열) 상장만
  넣고, OTC·기타는 넣지 않고 수를 센다. 파일의 거래소 표기 문자열은 위 403 때문에 아직 확인하지 못했다 — 구현 때 실제 파일로 확인해
  코드 상수로 고정하고, 이 문서에 새 절로 그 값을 적는다.
- `category`: 최근 연간 보고서 양식이 10-K 면 `Domestic Common Stock`, 20-F·40-F 면 `ADR Common Stock`. 둘 다 없으면 넣지 않고 센다.
  티커가 우선주·워런트·유닛 꼴(`-P`·`.W`·`.U`·`-WT` 등 접미)이면 넣지 않고 센다. ETF 는 §3.3 의 ETF 목록만 `category = 'ETF'` 로 넣는다.
- `industry`: §3.4. `siccode`: `submissions.sic`. `is_delisted = 'N'`(전부 현재 상장 — §3.5).

### 3.2 `fundamentals` (dimension `ARQ`)

코드가 읽는 열만 채운다(2026-12-06 실측 20여 개: `revenue cor opinc ebit ebitda depamor netinc taxexp intexp capex ncfo fcf
cashneq debt debtc equity assets intangibles invcap sharesbas`). 나머지 열은 NULL 이다 — 0 으로 채우지 않는다.

- **개념 대체 사슬.** 같은 값이 회사·연도에 따라 다른 us-gaap 개념으로 보고된다. 실측: Apple 의 `Revenues` 는 2018 에서 끝나고
  이후 매출은 다른 개념이다. 열마다 개념 목록을 순서대로 선언하고(코드 상수, `msa.basis` 등록), 분기마다 **목록의 앞에서부터
  처음 값이 있는 개념**을 쓴다. 어떤 개념을 썼는지 행마다 남긴다.
- **분기화.** 손익·현금흐름은 10-Q 가 누적(YTD)으로, 10-K 가 연간으로 보고한다. 분기값 = 해당 누적 − 직전 누적, 4분기 =
  연간 − 1~3분기 합. 직전 값이 없으면 그 분기는 NULL 이다. 재무상태표 항목은 시점 값 그대로다.
- **PIT.** `calendardate` = 보고 기간 말, `datekey` = 그 기간 값이 **처음** 공시된 `filed`. 뒤 공시의 재표시 값은 쓰지 않는다
  (Sharadar ARQ 의 as-reported 와 같은 태도, `docs/08` §4.1).
- **파생.** `ebitda = opinc + depamor`, `fcf = ncfo − capex`(capex 는 음수 부호 Sharadar 규약에 맞춘다), `debt = debtc + 장기부채`,
  `invcap = debt + equity − cashneq`. 구성 항목 하나라도 NULL 이면 파생값도 NULL.
- **기간.** XBRL 의무화 이후(대략 2009~2011)만 있다. 자기이력 백분위 창이 그만큼 짧아지는 것을 적재 리포트에 적는다.

### 3.3 `prices`

- 공급자 플러그인(yfinance 기본, Alpaca 대체). 둘 다 같은 출력: `ticker date close closeunadj volume dividends high low open`.
  `close` 는 분할·배당 조정, `closeunadj` 는 원가 — Sharadar 와 같은 뜻.
- `mcap = closeunadj × 발행주식수`. 발행주식수는 그 날짜 이전에 공시된(`filed ≤ date`) 최신 `dei:EntityCommonStockSharesOutstanding`.
  `ev = mcap + debt − cashneq`(같은 PIT 규칙). `short_interest` 는 NULL.
- ETF: `state/themes.yaml` 의 `etf_proxy`·`etf_proxy_alt` 전부 + `SPY` 를 같은 공급자로 `prices` 에 넣는다.
  `store.etf_prices` 가 지금은 Sharadar 벌크만 읽으므로 **스토어 `prices` 를 먼저 보게** 바꾼다(`close_series` 는 이미 그 순서).
- 요청한 종목 중 공급자가 돌려주지 않은 것은 실패로 숨기지 않고 센다(`CLAUDE.md` §2).

### 3.4 업종 대응 (SIC → 152 라벨)

동결된 Sharadar 스토어(2026-09-10)의 보통주 `(siccode, industry)` 쌍에서 **SIC 마다 가장 많은 종목이 가진 라벨**로 대응표를 만들어
`state/sic_industry.csv` 로 커밋한다. 동수면 라벨 이름의 사전순 첫째. 대응표에 없는 SIC 는 미분류로 센다.
`themes.yaml` 의 `include_tickers`·`exclude_tickers` 는 그대로 적용된다.

**이 설계는 결과의 일부를 먼저 보고 정했다 — 적어 둔다.** 작성 중에 대응표의 순도를 쟀다: SIC 434개 중 328개가 둘 이상의 라벨에
걸쳐 있고, 가장 흔한 라벨을 고르면 보통주 19,606 종목 중 **82.9%** 가 Sharadar 와 같은 라벨을 받는다. §4 의 기준은 이 수를 본 뒤에
적었다. 그리고 이 대응표는 비교 대상인 Sharadar 스토어에서 만들었으므로, §4 의 배정 일치율은 **표본 안 추정 — 실제보다 좋게 나오는
상한**이다.

### 3.5 없는 것

- **폐지 종목**: 무료 소스 어디에도 가격이 없다. 테마 지수의 과거 구간이 생존 종목만으로 만들어진다 — 자기이력 백분위가 낙관 쪽으로
  기운다(`docs/01` §5). `actions` 는 빈 테이블이다(E 블록의 진입·퇴출 수가 0 이 아니라 결측으로 보고돼야 한다 — 구현에서 확인한다).
- `estimates`·`insiders`·`institutions`·`sp500`: 빈 테이블.

### 3.6 `store_meta` 와 경로 차단

`source = free`, `price_provider = yfinance|alpaca`, `built_at`, `survivorship_free = false`, `min_tickers`(실제 적재 수).
`survivorship_free` 가 `true` 가 아닌 스토어로 `msa backtest` 를 부르면 예외. 일일 다이제스트·스캔 리포트 머리에 스토어 출처와
"폐지 종목 없음 — 과거 구간이 생존 종목만으로 계산됨" 을 적는다. `msa doctor` 가 출처를 보여 준다.

## 4. 비교 — 무엇을 재고 무엇으로 판정하나

같은 기준일 **2026-09-10** 에 두 스토어(동결 Sharadar · 무료)로 `msa scan` 과 `msa picks` 를 돌려 잰다. 가격 공급자는 기본값(yfinance).

| # | 지표 | 정의 | 합격 기준 |
|---|---|---|---|
| M1 | 커버리지 감사 | 무료 스토어 스캔의 미분류 시총 비율 | 스캔이 멈추지 않는다 (기존 임계 그대로) |
| M2 | 테마 배정 일치 | 테마마다 두 스토어의 상장 구성원 자카드, 134 테마 중앙값 | ≥ 0.70 |
| M3 | 테마 점수 순위 | 자격 테마 전체에서 `score` 의 스피어만 상관 | ≥ 0.70 |
| M4 | 시총 | 양쪽에 있는 종목의 \|log(무료/Sharadar)\| 중앙값 | ≤ 0.05 |
| M5 | 하드 제외 판정 | 양쪽 명단에 있는 종목 중 하드 제외 통과/탈락이 같은 비율 | ≥ 0.80 |

**기준값 다섯은 근거가 없다** (`NoBasis`, `msa.basis` 에 등록한다). 고를 근거가 없어 "대부분 같다" 를 숫자로 적은 것이다.
부차로 블록 A~F 각각의 순위 상관, 테마별 자카드 분포, 결측 열 비율을 함께 싣되 판정에 쓰지 않는다.

## 5. 결과별 조치 — 미리 고정한다

- **다섯 모두 합격**: 무료 스토어를 README 의 기본 경로로 안내한다. 리포트 머리의 출처·생존 편향 표기는 그대로 둔다.
- **하나라도 불합격**: 무료 스토어는 제공하되 "실험적" 으로 안내하고, 불합격 지표와 값을 README 표와 리포트 머리에 적는다.
- **어느 경우든 대응 규칙·개념 사슬을 일치율이 오르는 방향으로 고치지 않는다** (`CLAUDE.md` §1). 고칠 수 있는 것은 **공시 원문 하나로
  증명되는 정의 오류**뿐이다(예: capex 부호를 거꾸로 씀). 그런 수정은 이 문서에 새 절로 덧붙이고(해당 공시 링크 포함), 비교를 다시
  돌려 두 결과를 모두 남긴다.

## 6. 해석 경계

- 일치는 정확성이 아니다. Sharadar 도 정답이 아니라 다른 가공이다.
- 합격해도 무료 스토어로 백테스트는 하지 않는다(§3.6). 점수의 예측력 주장(`docs/backtest-l1.md`)은 Sharadar 스토어의 것이다.
- M2 는 §3.4 대로 상한이다.

## 7. 실행 순서

1. `store_meta` 확장 · 백테스트 차단 · 리포트 출처 표기 · `etf_prices` 가 스토어 `prices` 를 먼저 봄
2. EDGAR 재무 적재(개념 사슬·분기화·PIT) — 실제 공시 응답을 줄인 픽스처로 테스트
3. `tickers`(거래소·양식·SIC) + 업종 대응표
4. 가격 공급자(yfinance·Alpaca) + `msa data ingest --source free`
5. §4 비교 실행 → `docs/free-data-check.md`, README 갱신

## 8. 덧붙임 (2026-12-07) — 적재 전에 찾은 정의 오류와 구현 선언

§7 의 2단계(EDGAR 재무 변환)를 구현하다가 §3.2 의 파생 정의가 Sharadar 열의 뜻과 다르다는 것을 찾았다. **무료 스토어는
아직 만들어지지 않았고 §4 비교는 한 번도 돌지 않았다** — 고친 것은 일치율을 본 뒤가 아니라 정의 자체다(§5 가 허용하는 종류).
§5 는 "공시 원문 하나로 증명" 을 요구하는데, 여기 근거는 그보다 강한 쪽이다: 동결 Sharadar 스토어 전체에서 항등식이 성립하는지
쟀다. 아래 공시 대조(AAPL 2024-06-29 · NVDA 2024-07-28 · KO 2024-06-28 의 10-Q)는 그 항등식이 공시 항목으로 무엇인지 보인다.

### 8.1 파생 정의 — 고친다

실측: Sharadar `fundamentals` ARQ, `calendardate ≥ 2015-01-01`, 구성 항목이 모두 있는 행(182,341행).

| 열 | §3.2 | 고친 정의 | 성립 비율 |
|---|---|---|---|
| `ebit` | (정의 없음) | `netinc + taxexp + intexp` | 100% |
| `ebitda` | `opinc + depamor` | `ebit + depamor` | 100% |
| `fcf` | `ncfo − capex` (부호 맞춤) | `ncfo + capex` — capex 는 음수. 뜻은 같고 식을 바로 적었다 | 100% |
| `debt` | `debtc + 장기부채` | `debtc + debtnc` | 97.5% |
| `invcap` | `debt + equity − cashneq` | `debt + assets − intangibles − cashneq − liabilitiesc` | 97% |

`invcap` 예: KO 2024-06-30 = 43,817 + 101,202 − 32,305 − 17,399 − 29,263 = **66,052** (Sharadar 값과 같다, 백만 달러).
AAPL·MSFT·XOM·NVDA·F 의 2024-06-30 행도 정확히 맞는다. 그래서 `debtnc`·`liabilitiesc` 도 채우는 열에 넣는다.

### 8.2 NULL 과 0 — Sharadar 규약을 따르고, 0 으로 채운 것은 센다

실측(같은 스토어, 241,817행): **재무제표 단위로** 비어 있으면 그 표의 열이 전부 NULL 이다(손익 3.6% · 현금흐름 5.9% ·
재무상태표 0%). 표가 있는데 보고하지 않은 항목은 **0** 이다(`intexp` 0 인 행 29.7% · `intangibles` 31.7%). `debtc`·`debtnc`·
`liabilitiesc` 만 18.4% 가 NULL 인데, 유동/비유동 구분이 없는 재무상태표(은행·보험 등)다.

- 표의 존재: 그 분기의 `netinc`(손익) · `ncfo`(현금흐름) · `assets`(재무상태표)를 만들 수 있으면 그 표가 있다.
- 표가 있을 때 **구성 항목**(`cor taxexp intexp depamor capex intangibles debtc debtnc`)은 개념을 못 찾으면 0 이다. 개념 사슬에
  빠진 개념도 0 으로 보이게 되므로, 적재 리포트가 **열마다 0 으로 채운 칸 수를 센다**(`CLAUDE.md` §2).
- **핵심 항목**(`revenue opinc netinc ncfo assets equity cashneq sharesbas`)은 못 찾으면 NULL 이다. `revenue` 는 Sharadar 와
  다르다(매출 없는 회사를 Sharadar 는 0 으로 적는다) — 사슬의 빈틈이 "매출 0" 으로 보이면 안 되기 때문이다.
- `LiabilitiesCurrent` 가 없으면(구분 없는 재무상태표) `liabilitiesc`·`debtc`·`debtnc` 는 NULL, `debt` 는 단기차입 + `LongTermDebt`,
  `invcap` 은 NULL 이다.

### 8.3 개념 사슬 — `msa.data.edgar.FIELDS`

사슬은 코드에 선언하고, 행마다 실제로 쓴 개념을 남긴다(적재 때 `fundamentals_provenance` 테이블). §3.2 는 사슬을 `msa.basis` 에
등록한다고 적었지만, `msa.basis` 는 판정을 만드는 필터 상수만 받는다(데이터 위생 상수는 넣지 않는다는 그 모듈의 규칙) — 그래서
등록 대신 코드 선언 + 행별 출처로 둔다. 세 공시로 대조한 것:

| 열 | 사슬 (앞에서부터 처음 있는 것, `+` 는 있는 것만 더함) | 대조 |
|---|---|---|
| `cashneq` | `CashCashEquivalentsAndShortTermInvestments` → `CashAndCashEquivalentsAtCarryingValue` → `Cash` | KO 17,399(앞의 것) · AAPL 25,565 · NVDA 8,563 = Sharadar |
| `debtc` | `DebtCurrent` → (`ShortTermBorrowings` → `NotesAndLoansPayable` → `CommercialPaper`) + (`LongTermDebtAndCapitalLeaseObligationsCurrent` → `LongTermDebtCurrent`) | AAPL 2,994 + 12,114 = 15,108 · KO 3,793 + 1,939 = 5,732 · NVDA 0 = Sharadar |
| `debtnc` | `LongTermDebtAndCapitalLeaseObligations` → `LongTermDebtNoncurrent` | AAPL 86,196 · KO 38,085 = Sharadar. NVDA 는 아래 |
| `intangibles` | `IntangibleAssetsNetIncludingGoodwill` → `Goodwill` + (`IntangibleAssetsNetExcludingGoodwill` → (`IndefiniteLivedIntangibleAssetsExcludingGoodwill` → `IndefiniteLivedTrademarks` + `IndefiniteLivedFranchiseRights`) + (`OtherIntangibleAssetsNet` → `FiniteLivedIntangibleAssetsNet`)) | NVDA 4,622 + 952 = 5,574 · KO 18,324 + 13,510 + 471 = 32,305 = Sharadar |
| `capex` | −(`PaymentsToAcquirePropertyPlantAndEquipment` → `PaymentsToAcquireProductiveAssets`) + (`ProceedsFromSaleOfPropertyPlantAndEquipment` → `ProceedsFromSaleOfProductiveAssets`) | KO 2024-Q2 −((792 − 21) − (370 − 14)) = −415 · Q1 −(370 − 14) = −356 = Sharadar |
| `sharesbas` | 그 분기 첫 공시의 표지 `dei:EntityCommonStockSharesOutstanding` → 3개월 `WeightedAverageNumberOfSharesOutstandingBasic` | AAPL 15,204,137,000 = Sharadar |

표에 없는 열(`revenue cor opinc netinc taxexp intexp ncfo depamor assets equity`)의 사슬은 `FIELDS` 에 있다. `netinc` 의
둘째 개념 `ProfitLoss` 는 비지배지분을 포함한다 — `NetIncomeLoss` 가 없는 회사에서만 쓴다.

**알고도 두는 차이 — 운용리스.** Sharadar 는 재무상태표 본문에 따로 적힌 운용리스 부채를 부채에 넣는다: NVDA `debtnc` 9,765 =
`LongTermDebtNoncurrent` 8,461 + `OperatingLeaseLiabilityNoncurrent` 1,304. 그런데 본문에 따로 적히지 않은 유동분 250 은 `debtc`(0)에
없다. 무엇이 본문에 있는지는 `companyfacts` 로 알 수 없으므로(표시 링크베이스가 필요하다) **운용리스는 어디에도 넣지 않는다.**
NVDA `debtnc` 는 8,461 이 된다. 이 차이는 §4 비교를 보고 고치지 않는다.

### 8.4 분기화·PIT 의 구현 선언

- 기간 길이 80~100일인 사실을 3개월 값으로 본다(13주 = 91일, 52/53주 회계연도의 분기 길이 84~98일을 품는다). 없으면 시작일이 같은
  누적값끼리 뺀다(6개월 − 3개월, 9개월 − 6개월, 연간 − 9개월).
- 같은 기간의 값이 여러 공시에 있으면 **처음 공시된 값**을 쓴다. 뺄셈 값의 공시일은 두 값 중 늦은 쪽이다.
- `calendardate` = 기간 말에 가장 가까운 달력 분기 말(NVDA 2024-07-28 → 2024-06-30, Sharadar 와 같다). 두 기간이 같은 달력 분기로
  가면 늦은 기간을 쓰고 버린 수를 센다.
- `datekey` = 그 기간 말의 `Assets` 가 처음 공시된 날. 값의 공시일이 `datekey` 보다 늦은 열은 NULL 이다 — `datekey` 에 알 수
  없던 값이다.
- 통화는 USD 만 쓴다. 다른 통화로만 보고한 회사(주로 20-F)는 넣지 않고 센다.

### 8.5 구현 중 더 찾은 정의 오류 — 고친다 (같은 날, 비교 전)

세 회사의 픽스처 기간 전체(2022-09-30~2024-12-31, 분기 10개씩)를 Sharadar 와 열마다 대조하다가 더 찾았다. 모두 **공시
원문 하나로 증명된다.** 대조는 구성 규칙이 공시를 바르게 읽는지 보는 것이지 §4 의 비교가 아니다 — 무료 스토어는 아직 없다.

| 무엇 | 고치기 전 | 고친 뒤 | 증명 |
|---|---|---|---|
| `capex` | 취득만 | 취득 − 처분 수입 (§8.3 표) | KO 10-Q 2024-Q1·Q2: 처분 수입 14·21 을 빼야 Sharadar −356·−415 |
| 사슬과 PIT 의 순서 | 사슬로 개념을 고른 뒤 그 값이 `datekey` 뒤면 NULL | `datekey` 까지 공시된 사실만으로 사슬을 평가 | KO 2024-Q2 10-Q 는 이자비용을 `InterestExpenseNonoperating` 로 적었고, 다음 해 공시가 같은 분기를 `InterestExpense` 로 다시 적었다. 앞의 방식이면 418 이 NULL 이 된다 |
| 무형자산 기타 항목 순서 | `FiniteLivedIntangibleAssetsNet` 먼저 | `OtherIntangibleAssetsNet` 먼저 | KO 10-K 2022 본문 '기타 무형자산' 635 = 유한 460 + 기타 비한정 175. 유한 쪽은 주석의 부분합이다 |
| 분기값을 못 만든 항목 | 0 (보고 안 함으로 봄) | NULL, `underivable` 로 센다 | 개념이 그 기간에 보고됐는데 직전 누적이 없으면 모르는 값이지 0 이 아니다 |
| `sharesbas` 분할 | 공시 원문 | **분할 소급 조정** — `split_adjust`, 분할 이력은 가격 공급자가 준다(§7 의 4단계) | NVDA 2022-09-30 Sharadar 24,600 = 원문 2,460 × 10 (2024-06 10:1 분할). 조정하지 않으면 L4 `dilution_3y` 가 분할을 10배 희석으로 본다 |

**알고도 두는 차이 — 자체 확장 개념.** NVDA FY2023 10-Q 들의 capex 는 `companyfacts` 에 없다(회사 자체 확장 개념으로 적은
것으로 보인다 — `companyfacts` 는 us-gaap·dei 만 담는다). 같은 값이 1년 뒤 공시의 비교 열에 us-gaap 로 나오지만 그것은
`datekey` 뒤다. Sharadar 는 그 분기들에 −530·−509·−248·−289·−278 을 갖고, 무료 스토어는 NULL 이며 `after_datekey` 로 센다.

대조 결과(고친 뒤): AAPL·KO 는 10분기 전 열과 `datekey` 가 Sharadar 와 같다. NVDA 는 위 두 차이(운용리스 §8.3 · 자체 확장
개념)만 남는다.
