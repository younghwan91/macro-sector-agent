# 접근성 로드맵 — 처음 온 사람이 실제 데이터로 돌릴 수 있게

**목표:** 이 저장소를 처음 본 사람이 **유료 구독·로컬 스토어 없이** 설치 → 데모 → 실제 데이터로 오늘의 스캔·명단까지
가는 길을 만든다. 설치조차 하지 않을 사람에게는 읽기 전용 리포트 페이지를 준다.

**완료 기준 (전체):** 새 머신(Linux·macOS·Windows)에서 유료 키 없이 `uvx macro-sector-agent doctor` → `demo` →
`run daily` 가 끝나고, `digest.md` 의 스토어 기준일이 전 거래일이다. CI 가 그 경로(합성 데이터)를 세 OS 에서 돌린다.

## 1. 현황 진단 (2026-12-06)

GitHub 이슈는 **0건**(열림·닫힘 모두), 스타·포크 0. 외부 사용자가 아직 없어서 막힌 지점이 이슈로 올라오지 않았다.
아래는 저장소를 직접 읽고 찾은 막힌 지점이다.

| # | 막힌 지점 | 근거 | 영향 |
|---|---|---|---|
| B1 | **데이터를 구할 방법이 없다.** `scan`·`picks`·`run daily` 는 `~/data/us_micro.duckdb` 가 필요한데, 이 스토어는 유료 Sharadar 벌크를 다른 저장소(`portfolio-research` 의 `opt-factor ingest`)가 적재한 것이다. README 는 "로컬 DuckDB 스토어만 있으면" 이라고만 쓴다 | `src/msa/data/store.py`, `src/msa/config.py` | 외부 사용자는 데모 이후 한 걸음도 못 간다. **가장 큰 장벽** |
| B2 | **저자 본인의 스토어도 2026-09-10 에서 멈췄다.** Sharadar 구독 해지(2026-09-14) | `CLAUDE.md` 운영 흐름 | 일일 리포트가 석 달째 같은 기준일. B1 을 풀면 이것도 풀린다 |
| B3 | 테마 배정이 Sharadar `tickers.industry` 라벨 152종에 묶여 있다 | `state/themes.yaml` 머리글 `industry_match` | 다른 데이터원으로 바꾸려면 업종 대응표가 필요하다 |
| B4 | 데이터 계층 밖에서 원시 SQL 이 스토어 테이블명(`prices`·`fundamentals`·`tickers`·`actions`)을 직접 부른다 — `cli.py` 포함 7개 모듈 19곳 | `cli.py`·`l1/panel.py`·`l1/fundamentals.py`·`l4/features.py`·`l4/backtest.py`·`l4/structures.py`·`l3/contracts.py` | 백엔드를 바꿀 때 **스키마를 계약으로 고정**하는 편이 인터페이스를 새로 짜는 것보다 싸다 |
| B5 | 데모가 L3 한 라운드(우라늄, 가짜 응답)만 보여 준다. 이 도구의 본체인 스캔 → 명단 → 포트는 볼 수 없다 | `scripts/demo.py` | "무엇을 얻는가" 를 설치 직후에 확인할 수 없다 |
| B6 | 설치가 `git clone` + `make` + `uv` 전제. PyPI 배포 없음(`msa` 이름은 이미 PyPI 에 있다, `macro-sector-agent` 는 비어 있음). `state/` 기본값이 `<repo>/state` 라 저장소 밖 설치가 어색하다 | `Makefile`, `pyproject.toml`, `config.py` | Windows 사용자와 "써만 보려는" 사용자가 떨어진다 |
| B7 | 환경 점검 수단이 없다. 무엇이 빠졌는지(스토어·`claude` CLI·`FRED_API_KEY`)는 각 명령이 실패할 때 알게 된다 | — | 첫 실행 실패가 곧 이탈 |
| B8 | 기여 경로가 없다 — 이슈 템플릿·CONTRIBUTING·good first issue 라벨 없음 | `.github/` | 버그를 봐도 어떻게 알릴지 모른다 |
| B9 | CLI 도움말·리포트가 한국어 전용. README·가이드는 영문판이 있다 | `msa --help` | 영어권 사용자는 산출물을 못 읽는다 (우선순위 낮음) |
| B10 | `research` 는 `claude` CLI 또는 Anthropic 키가 있어야 한다 | `l3/providers.py` | L3 없이도 스캔·명단은 돈다 — 이 사실을 알려 주면 충분하다 |

## 2. 원칙 — 이 계획이 넘지 않는 선

- **가중치·임계는 그대로다** (`CLAUDE.md` §1). 데이터원이 바뀌어 점수가 달라져도 값을 옮기지 않는다. 두 데이터원의
  겹치는 기간을 비교하는 것은 **확인**이고, 그 결과는 기록만 한다.
- **무료 데이터는 생존 편향이 있다.** 폐지 종목 가격이 빠진 스토어로는 백테스트 경로(`docs/10` §2)를 돌리지 않는다 —
  코드가 스토어 출처를 읽고 거부한다 (PIT 규약). 무료 스토어는 **오늘의 스캔 경로** 전용이다.
- **결측은 센다** (§2). 무료 소스가 덜 주는 것(종목·기간·필드)은 적재 리포트와 `msa data status` 에 수로 남긴다.
  미분류 시총 임계를 넘으면 지금처럼 스캔을 멈춘다.
- **공개 페이지에 성과 수치를 싣지 않는다** (§7), 투자 조언 고지를 단다 (§8).

## 3. 단계

순서는 비용 대비 효과다. P0 는 바로 할 수 있고, P2 가 진짜 장벽(B1·B2)을 푼다. P3·P4 는 P2 에 기댄다.

### P0 · 첫 1분 (작은 PR 3개)

| 항목 | 내용 | 완료 판정 |
|---|---|---|
| P0-1 `msa doctor` | Python·uv·스토어 경로와 기준일·`claude` CLI·`FRED_API_KEY`·`state/` 쓰기 권한을 점검하고, 빠진 것마다 다음 명령 한 줄을 출력. 무엇이 없어도 실행 가능한 명령 목록을 함께 보여 준다 | 합성 환경 테스트 4종(전부 있음·스토어 없음·CLI 없음·키 없음). 종료코드 0/1 |
| P0-2 README "무엇이 필요한가" 표 | 세 줄: **아무것도 없음**(데모) · **무료 키**(P2 이후 스캔·명단) · **Sharadar 스토어**(백테스트). 스토어를 구하는 방법이 지금은 공개돼 있지 않다는 사실을 그대로 적는다. `make` 없이 쓰는 `uv run` 명령 병기 | 처음 읽는 사람이 1분 안에 자기 위치를 안다 |
| P0-3 기여 경로 | `.github/ISSUE_TEMPLATE/`(버그·데이터원 요청·질문), `CONTRIBUTING.md`(`make check`, "가중치 바꾸는 PR 은 사전 등록부터" 를 쉬운 말로), `good first issue` 라벨 3~5건 등록 | 템플릿이 새 이슈 화면에 뜬다 |

### P1 · 전체 파이프라인 합성 데모

`tests/` 의 합성 픽스처로 작은 합성 DuckDB(테마 4~5개, 종목 수십 개, 10년치)를 만들고 `scan → picks → digest`
를 한 번에 돌리는 `msa demo`(기존 `make demo` 대체, L3 재생 포함). 출력 첫 줄에 "합성 데이터" 고지.

- 완료 판정: 키·네트워크 없이 1분 안에 `digest.md` 가 나온다. CI 가 매 PR 에서 돌린다.

### P2 · 무료 데이터 백엔드 (핵심)

데이터 계약을 바꾸는 일이라 **설계 문서를 먼저 쓴다** — `docs/28-design-question-free-data.md` (사전 등록 형식:
후보 소스, 비교 지표, 합격 기준을 결과를 보기 전에 고정).

설계 방향(초안):

1. **스키마가 계약이다.** 새 인터페이스를 짜지 않고, `msa data ingest --source free` 가 지금 스토어와 **같은 테이블·컬럼·단위**
   의 DuckDB 를 만든다. B4 의 원시 SQL 19곳은 그대로 둔다. 계약은 `src/msa/data/schema.py` 의 `STORE_SCHEMA`(P1 에서 실측으로
   고정, `data` 테스트가 실제 스토어와 대조)이고, 스토어 자기 선언은 `store_meta`(key·value) 표다 — P1 에서 `source`·`min_tickers`
   를 넣었고, P2 는 `built_at`·`survivorship_free` 를 더한다.
   - **ETF 가격은 지금 Sharadar 벌크 `funds.csv.zip` 에서만 읽힌다** (`store.etf_prices`, P1 에서 확인). 무료 스토어는 ETF 를
     `prices` 에 넣으므로, `etf_prices` 가 스토어 `prices` 를 먼저 보게 바꿔야 한다 (`close_series` 는 이미 그 순서다).
2. **재무: SEC EDGAR XBRL** (`companyfacts`, 키 불필요). 사실마다 `filed` 날짜가 있어 `datekey` 를 PIT 로 채울 수 있다.
   2009 이전은 없다 — 자기이력 백분위 창이 짧아지는 것을 적재 리포트에 적는다.
3. **가격·시총: 공급자 플러그인.** 기본 공급자는 결정 필요(§4 질문 1). 시총 = 가격 × EDGAR `EntityCommonStockSharesOutstanding`.
   ETF 가격(축 1 실물 참조)도 같은 공급자.
4. **업종 대응(B3):** SEC SIC 코드 → 152 라벨 → 버킷 대응표를 `state/` 에 커밋. 대응이 안 되는 종목은 미분류로 세고,
   커버리지 감사가 임계를 넘으면 스캔 중단(기존 동작).
5. **백테스트 차단:** `meta.survivorship_free = false` 인 스토어로 `msa backtest` 를 부르면 예외.
6. **겹치는 날 비교:** 2026-09-10 기준으로 Sharadar 스토어와 무료 스토어를 나란히 놓고 테마 배정 일치율, 시총 차이,
   블록 백분위의 순위 상관을 `docs/free-data-check.md` 에 기록한다. **값은 옮기지 않는다.**

- 완료 판정: 새 머신에서 유료 키 없이 `msa data ingest --source free` → `msa run daily` 가 끝나고 스토어 기준일이 전 거래일.
  커버리지 감사 통과. 비교 문서 작성. 저자의 일일 리포트가 다시 움직인다.
- 예상 규모: PR 4~6개 (EDGAR 적재 · 가격 공급자 · 업종 대응 · meta/백테스트 차단 · 비교 문서 · 문서 갱신).

### P3 · 설치 한 줄

- 배포명 `macro-sector-agent`(명령은 `msa` 유지)로 PyPI 배포 → `uvx macro-sector-agent demo`.
- `themes.yaml` 등 필수 설정을 패키지 데이터로 넣고, 저장소 밖에서 실행하면 `state/` 기본값을 사용자 데이터 디렉터리로.
- CI 에 macOS·Windows 를 추가 (`not data and not net` + 합성 데모).
- 완료 판정: 저장소를 클론하지 않은 Windows 머신에서 `uvx` 로 데모가 돈다.

### P4 · 설치 없이 보는 페이지

> **2026-12-06 범위 변경:** 실제 데이터 페이지는 보류, `msa demo` 합성 결과만 공개한다 (§4-2). 아래는 원안이다.

GitHub Actions 가 주 1회 무료 데이터로 스캔·명단을 돌려 GitHub Pages 에 올린다. L3 는 CI 에서 돌리지 않으므로 명단에
"논지 없음 — L3 미실행" 이 그대로 붙는다(현재 설계 그대로). 성과 수치 없음, 고지 포함.

- 선행 조건: P2, 그리고 가격 공급자 약관이 파생 지표 공개를 허락하는지 확인.
- 완료 판정: 링크 하나로 최신 스코어보드와 테마별 명단을 볼 수 있다.

### P5 · 언어와 LLM 선택지 (낮은 우선순위)

- 리포트(`digest.md`) 영문 출력 옵션. CLI 도움말 전체 번역은 하지 않는다.
- L3 공급자에 OpenAI 호환 엔드포인트(로컬 모델 포함) 추가 검토. 증거 스키마(§3)는 공급자와 무관하게 그대로 적용된다.

## 4. 결정 (2026-12-06 사용자)

1. **가격 공급자: yfinance 기본 + Alpaca 무료 대체.** 처음 추천(Tiingo 기본)은 철회했다 — Tiingo 무료 등급은
   "Unique Symbols per Month 500"·"Internal Use Only" 라 종목 약 6,000개를 감당하지 못한다(tiingo.com/about/pricing).
2. **P4: 실제 데이터 공개 페이지는 보류, 합성 데모(`msa demo`) 결과만 공개.** 무료 가격 데이터 약관이 개인 용도로 제한된다.
3. GitHub Discussions: 결정 안 함 — 이슈 양식의 "질문" 으로 대신한다.
4. 업종 대응표의 라벨 문자열: 152 라벨은 이미 `state/themes.yaml` 에 커밋돼 있어 새로 생기는 문제가 아니다.

P2 의 구성 규칙·비교 기준은 `docs/28-design-question-free-data.md`(사전 등록)가 정본이다.

## 5. 진행 기록

| 날짜 | 단계 | PR | 결과 |
|---|---|---|---|
| 2026-12-06 | 계획 | #13 | 이 문서 |
| 2026-12-06 | P0-1 | #14 | `msa doctor` |
| 2026-12-06 | P0-2 | #15 | README "무엇이 있으면 무엇을 돌릴 수 있나" 표, `make` 없는 명령 |
| 2026-12-06 | P0-3 | #16 | `CONTRIBUTING.md`, 이슈 양식 4종, 라벨 `data`·`design`, good first issue #17·#18·#19 |
| 2026-12-06 | P1 | #20 | `msa demo` — 합성 스토어(테마 6·종목 48)로 실제 일일 파이프라인. `STORE_SCHEMA`·`store_meta` 계약, 빈 ETF 요청 수정 |
| 2026-12-07 | P2 사전 등록 | #24 | `docs/28` — 구성 규칙·비교 기준·결과별 조치 |
| 2026-12-07 | P2-1 | #26 | 선언 스토어 경로: 백테스트 차단 4곳, 스캔 리포트·다이제스트·doctor 출처 표기, ETF 를 스토어 prices 에서 |
| 2026-12-07 | P2-2 | #27 | EDGAR 재무 변환·SEC 클라이언트. 정의 오류를 비교 전에 고쳐 `docs/28` §8 에 덧붙임. AAPL·KO 10분기 전 열 Sharadar 와 일치 |

P1 중 발견한 기존 문제 (이번 변경과 무관, main 에서도 같음): `make test-all` 의 `test_store_data.py` 2건이 실패한다 —
NVDA 2024-06-06 조정 종가 기대값 120.793 vs 현재 스토어 120.654, 가격 없는 폐지 종목 허용 1 vs 실제 2(`EZT`·`TPTA`).
스토어 값이 테스트 작성 이후 바뀐 것으로 보인다.
