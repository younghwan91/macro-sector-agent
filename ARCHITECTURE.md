# ARCHITECTURE — macro-sector-agent 시스템 구조

개발자용 참조 문서다. 각 계층의 설계 근거는 `docs/` 에 있고 여기서는 옮기지 않는다 — **무엇이
어디서 무엇을 읽고 어디에 쓰는가**만 적는다. 모든 서술은 `src/msa/` 코드 기준이며, 문서와 코드가
다르면 코드가 맞다(`docs/cli-reference.md` 머리말과 같은 원칙).

- 처음 읽는 순서: `README.md` → `docs/00-overview.md` → `docs/18-daily-run.md` → 이 문서 → 계층별 `docs/`
- 절대 규칙 전문: `docs/rules.md` (요약은 `CLAUDE.md` §1–§8)
- 명령 옵션의 최종 출처: `uv run msa <cmd> --help` (`src/msa/cli.py`)

---

## 1. 한눈에 보기

```
            외부(읽기 전용)                         이 저장소                               사람
┌──────────────────────────────┐   ┌──────────────────────────────────────────────┐   ┌──────────────┐
│ DuckDB 스토어 (MSA_DUCKDB)    │──▶│ L0 data   Store(read_only) · universe · pit   │   │              │
│ Sharadar 벌크 funds.csv.zip   │──▶│ L1 scan   134 테마 × 블록 A~F → 스코어보드     │   │              │
│ FRED (캐시 state/physical/)   │──▶│ L3 research   LLM 4역할 → thesis (테마만)     │   │ 명단에서     │
│ LLM: claude CLI / Anthropic   │──▶│ L3.5 balance · P2 regime · P3 stock-notes     │──▶│ 종목·시점·   │
│ 증거 URL (웹)                 │──▶│ L4 picks  하드 제외 → 적격 전부(동일가중)     │   │ 비중 결정    │
│ Telegram Bot API (발신만)     │◀──│ 트리아지 · 섹터 관문 체인 · 다이제스트        │   │ 저널 확정    │
└──────────────────────────────┘   │ L5 portfolio  SOCP·사다리·스탑 (제안)          │   │ 주문 집행    │
                                   │ ops  check · journal · ops · run <cadence>     │   └──────────────┘
                                   └──────────────────────────────────────────────┘
                                         ▲ 모든 산출물은 state/ (대부분 gitignore) · journal/ (커밋)
```

- **이 저장소는 데이터를 적재하지 않는다.** `msa.data.store.Store` 는 `duckdb.connect(read_only=True)` 로만
  연다. 스토어는 다른 저장소(portfolio-research `opt-factor ingest`, quant-airflow DAG)가 만들었고
  **2026-09-10 에서 멈춰 있다**(Sharadar 구독 2026-09-14 해지, `CLAUDE.md` '운영 흐름과 함정').
  무료 데이터 스토어는 `docs/28` 에 사전 등록돼 있고, 재무 변환기 `msa.data.edgar` 만 들어와 있으며
  CLI 명령에는 아직 연결되지 않았다.
- **L2(거시 인과 DAG)는 2026-08-23 에 제거됐다**(`docs/13` §9 · `journal/2026-08-23-l2-removed.md`).
  지금 `src/msa/l2/` 패키지는 그 L2 가 아니라 **P2 매크로 레짐(L2′)** 이다 — 트리아지 R 축의 계수로만
  쓰이고 테마 점수를 조정하지 않는다(`src/msa/l2/__init__.py`, `docs/25`). 되살리려면 새 설계 질문과
  사전 등록이 필요하다.

---

## 2. 계층 파이프라인

```mermaid
flowchart TD
    L0["L0 데이터<br/>msa.data (Store · universe · pit · fred · edgar)"]
    L1["L1 스캔 — msa scan<br/>msa.l1.scan.run_scan"]
    L3["L3 판별 — msa research (LLM)<br/>msa.l3.pipeline.run_research"]
    L35["L3.5 수급 — msa balance (LLM)<br/>msa.l35"]
    P2["P2 레짐 — msa regime (LLM)<br/>msa.l2 (L2′)"]
    L4["L4 명단 — msa picks<br/>msa.l4.picks.run_picks"]
    P3["P3 종목 노트 — msa stock-notes (LLM)<br/>msa.l4.analyst"]
    TRI["트리아지 · 섹터 관문 체인<br/>msa.triage · msa.sector"]
    ASM["배선 — msa portfolio-inputs<br/>msa.pipeline.assemble"]
    L5["L5 포트 — msa portfolio<br/>msa.l5.run.run_portfolio"]
    OPS["운영 — msa check · journal · ops<br/>msa.ops"]
    BT["관문 0 — msa backtest l1|l1-structures|l4|l4-structures"]
    HUMAN(("사람"))

    L0 --> L1 --> L3
    L1 -->|상위 K 자격 테마| L4
    L3 -->|thesis.yaml (편입 가능 여부)| L4
    L3 --> L35
    L4 --> TRI
    P2 -->|R 계수| TRI
    P3 -->|J_ticker| TRI
    L35 -->|관문 ④| TRI
    L3 -->|J_theme · 관문 ②③| TRI
    TRI --> HUMAN
    L4 --> ASM
    L3 --> ASM
    HUMAN -->|사람 논지 --human-theses| ASM
    ASM --> L5 -->|제안·미체결 positions-proposal| HUMAN
    HUMAN -->|positions.yaml · 저널 항목| OPS
    L0 --> BT
```

| 계층 | 명령 | 진입점 | 입력 | 산출(기본 `state/` 아래) | LLM |
|---|---|---|---|---|---|
| **L0 데이터** | `data status` · `data audit` · `data fred-fetch` · `data fred-lag` | `msa.data.store.Store` · `msa.data.universe` · `msa.data.fred.FredClient` | DuckDB · `funds.csv.zip` · FRED | `physical/fred/<SYMBOL>.csv` (fred-fetch) | 없음 |
| **L1 스캔** | `scan` | `msa.l1.scan.run_scan` → `prepare_inputs` | 스토어 · `themes.yaml` · ETF 벌크 · FRED 캐시 | `scans/<date>/` (scoreboard·indicators·indicator_pct·coverage·report·meta) · `cache/` | 없음 |
| **L3 판별** | `research <theme>` | `msa.l3.contracts.assemble_inputs` → `msa.l3.pipeline.run_research` | 최신 스캔 · 스토어(구성원 재무) · 직전 thesis · `docs/cases/*.md` | `theses/<date>/<theme>.thesis.yaml`·`.report.md` · `rejections-pending.yaml` · `contested.json` | 4역할 |
| **L3.5 수급** | `balance [themes]` | `msa.l35.analyst.run` · `msa.l35.balance.validate/write` | 편입 가능 thesis | `balance/<theme>.balance.yaml`·`.report.md` | 1역할 |
| **P2 레짐** | `regime` | `msa.l2.analyst.run` · `msa.l2.regime.validate/write` | 없음(웹 검색) | `regime/<YYYY-Www>.yaml` | 1역할 |
| **P3 종목 노트** | `stock-notes` | `msa.l4.analyst.candidates/run` | 최신 `daily/<date>/digest.json` 의 구획 I-A | `stock_notes/<TICKER>.yaml` | 1역할 |
| **L4 명단** | `picks <theme>` | `msa.l4.picks.run_picks` (`features` → `axes` → `barbell`) | 스토어 · `themes.yaml` · thesis · ETF·FRED | `picks/<date>/<theme>/` (ranking·excluded·report·meta) | 없음 |
| **배선** | `portfolio-inputs` | `msa.pipeline.assemble.assemble_inputs` | `picks/` · `theses/` 또는 사람 논지 | `portfolio_inputs/<date>/` (picks.csv·theses/·assemble_report.json·report.txt) | 없음 |
| **L5 포트** | `portfolio --inputs DIR` | `msa.l5.run.run_portfolio` | 입력 묶음 · `cases/cases.yaml` · `cache/` 의 테마 EW 수익률 | `portfolio/<date>/` (weights.csv·plan.md·diagnostics.json · 선택 positions-proposal.yaml·.md) | 없음 |
| **운영** | `check` · `journal *` · `ops *` | `msa.ops.check.run_check` · `msa.ops.journal` · `msa.ops.ingest.ingest_round` 등 | `positions.yaml` · 스토어 가격 · 저널 | `checks/<date>/` (report·alerts.json·journal-draft) · `journal/` · `rejections.yaml` · `watchlist.yaml` | 없음(`ops audit-evidence` 의 트리아지만 LLM) |
| **관문 0** | `backtest l1` · `l1-structures` · `l4` · `l4-structures` | `msa.l1.backtest` · `msa.l1.structures` · `msa.l4.backtest` · `msa.l4.structures` | 스토어 (`require_backtest_store` 통과 필수) | `backtests/l1/` · `backtests/l4/` · `backtests/l4-structures/` | 없음 |

계층별 깊이: L1 `docs/02`·`docs/12`·`docs/17` · L3 `docs/04`·`docs/05` · L3.5 `docs/26` · P2 `docs/25` ·
L4 `docs/06`·`docs/14`·`docs/15` · L5 `docs/07` · 운영 `docs/09` · 관문 `docs/10` · 트리아지 설계
`docs/superpowers/specs/2026-08-29-hedge-fund-evolution-design.md`.

### 2.1 계층별 핵심 판정 (코드 위치)

- **L1 스코어보드** — `msa.l1.scoreboard`: 블록 A~F 지표의 횡단면 백분위 → 블록 점수.
  자격 `pool = mean(A,B) ≥ POOL_MIN(0.5)`, 순위 `score` = C·E·F 의 `cycle_class` 가중합(S2 집계).
  D 는 어느 점수에도 들어가지 않는다. 미분류 시총 비율이 `UNCLASSIFIED_MCAP_MAX(0.05)` 이상이면
  `prepare_inputs` 가 `StoreError` 로 스캔을 멈춘다(`msa.l1.scan`).
- **L3 판별** — `msa.l3.pipeline`: supply ‖ catalyst ‖ bear(스코어를 숨긴 `BearInputs`) → referee →
  `gates.apply_gates` + `cycle_confidence`(파이썬이 계산) → `schema.validate_thesis` → 저장.
  편입 가능 하한 `PORTFOLIO_MIN_CONFIDENCE = 0.5`(`msa.l3.gates`). 라운드 디렉터리는 `io.dir_lock` 으로 잠근다.
- **L4 명단** — `msa.l4.axes` 하드 제외(런웨이·ND/EBITDA·만기벽·이자보상·희석·ADV·가격) 통과 **전부**가
  명단이다. S·T·M 축·종합·바벨 라벨은 관찰 지표다(2026-08-24 이후, `docs/06` §5.1·§6.1).
- **트리아지** — `msa.triage`: 읽는 순서 점수 `J·C·R`(`TRIAGE_WEIGHTS` 0.50/0.30/0.20)와 구획
  I-A/I-B/II/III. P2 레짐은 R 에만 곱한다(`REGIME_TILT` tailwind 1.00 · neutral 0.85 · headwind 0.70).
  수익률 순서가 아니다.
- **섹터 관문 체인** — `msa.sector`: ①forgotten(L1) ②not_a_trap(L3) ③evidence(실사+대장)
  ④balance(L3.5, `tightening` 만 통과) ⑤macro(P2) ⑥entry(구획 I-A). 가중합이 아니라 순서 있는 관문이며
  새 상수를 만들지 않는다.
- **L5** — `msa.l5.optimize`(cvxpy SOCP, C1~C6) · `ladders`(사다리 3단·Tier-1/2 스탑·시간 스탑·TP 3단) ·
  `plan`(매매계획서). `state/positions.yaml` 은 쓰지 않는다 — 승격은 사람이 한다.

---

## 3. 케이던스별 데이터 흐름

케이던스 오케스트레이터는 `msa.pipeline.run`(monthly·weekly·quarterly)과 `msa.pipeline.daily`(daily)다.
새 계산은 없고 각 계층의 진입점을 순서대로 부른 뒤 단계마다 `StepResult{status ∈ ok|skipped|unavailable|failed,
reason, outputs, seconds}` 를 `RunReport` 에 남긴다. **스캔 실패만 중단(exit 1)** 이고 나머지 단계 실패는
격리·보고한다(`CLAUDE.md` §2). 공통 산출: `state/runs/<asof>/<cadence>-report.md` · `<cadence>-run.json`.

### 3.1 `msa run daily` — 일간 후보 다이제스트 (`msa.pipeline.daily.run_daily`)

단계 순서는 `DAILY_STEPS` 그대로다.

```
 scan ──▶ select ──▶ picks ──▶ diff ──▶ check ──▶ digest ──▶ research ──▶ audit ──▶ triage ──▶ readme ──▶ (telegram)
  │         │          │         │        │         │           │            │          │           │
  │         │          │         │        │         │           │            │          │           └ --send 일 때만 deliver()
  │         │          │         │        │         │           │            │          └ README.md 의 MSA:LATEST 블록
  │         │          │         │        │         │           │            └ triage.csv + 레짐·노트·수급·리스크·섹터 블록
  │         │          │         │        │         │           └ 편입 가능 테마 증거 실사(HTTP) + 증거 트리아지(LLM)
  │         │          │         │        │         └ 편입 가능이 나올 때까지 위에서부터 L3 (claude_code)
  │         │          │         │        └ state/daily/<asof>/ digest.json·digest.md·report.txt
  │         │          │         └ state/positions.yaml 있을 때만 run_cadence_check(mode="daily") → state/checks/<asof>/
  │         │          └ 직전 state/daily/<날짜>/digest.json 과 비교
  │         └ 테마별 run_picks(write=False) — 실패는 테마별 격리
  └ run_scan(write=False) — 실패면 중단(exit 1), 단계 표만 남긴다
```

- **select** — `pipeline.run.select_themes`: 스코어보드 자격 상위 `--top-k`(기본 8) + `--themes` +
  **오늘 편입 가능인 thesis 의 테마 전부**(순위와 무관).
- **research** — `_research_until_eligible`: 지금 최선의 편입 가능 테마보다 점수가 높은 미판별 테마
  (`unjudged_above_best`)를 위에서부터 판별하고 편입 가능이 나오면 멈춘다. 제공자는 `claude_code` 고정.
  `--no-research`·`--no-write`·`claude` 가 PATH 에 없음 → `skipped`. 돌 때는 오늘 스캔을
  `state/scans/<asof>/` 에 저장해 L3 입력으로 쓴다(`write_scan_snapshot`).
- **audit** — `_audit_eligible`: `l3.evidence_audit.audit_thesis(http_fetch)` 로 claim 의 숫자가 원문에
  있는지 보고, `l3.evidence_triage.run_triage`(기본 `claude_code`)가 먼저 열 증거를 고른다. `--no-audit` 로 끈다.
- **triage** — `build_triage_block` 은 `state/evidence_resolutions/<theme>.yaml`(사람 처리 대장)을 읽고,
  `_balance_block`(`state/balance/`) · `_regime_block`(`state/regime/` 최신 주) ·
  `_stock_notes_block`(`state/stock_notes/`) · `_risk_block`(`themes.yaml` 의 `correlation_cluster`) ·
  `_sector_block`(관문 체인)을 다이제스트에 붙인다. 이 블록들은 **이미 저장된 LLM 산출물을 읽기만** 한다 —
  레짐·노트·수급을 새로 부르지 않는다.
- **readme** — `ops.readme_block.update_readme` 가 `REPO_ROOT/README.md` 의 `<!-- MSA:LATEST -->` …
  `<!-- /MSA:LATEST -->` 블록을 다시 쓴다. 마커가 없으면 `MarkerMissing` → `skipped`. 커밋은 사람이 한다.
- **telegram** — `--send` 이고 `write` 일 때만 `ops.alerts.deliver` 로 `AlertKind.DAILY_DIGEST` 를 보낸다.
  `--send` 가 없으면 보유 점검 알림까지 포함해 아무것도 나가지 않는다(`suppressed`).

### 3.2 `msa run weekly` (`msa.pipeline.run.run_weekly`)

```
run_scan(write=True → state/scans/<asof>/) ──▶ run_weekly_check (= msa check --weekly → state/checks/<asof>/) ──▶ weekly-report.md
```

`--send` 가 있어야 점검 알림을 텔레그램으로 보낸다. 주간 "경량 갱신" 은 따로 없다 — 캐시 덕에 전수 스캔이 빠르다.

### 3.3 `msa run monthly` (`msa.pipeline.run.run_monthly`)

```
scan ─▶ select ─▶ research ─▶ ingest ─▶ picks ─▶ assemble ─▶ portfolio ─▶ report
 │        │          │           │         │         │           │
 │        │          │           │         │         │           └ run_portfolio(emit_positions=True) → state/portfolio/<asof>/
 │        │          │           │         │         └ assemble_inputs → state/portfolio_inputs/<asof>/ (입력 계약 위반이면 failed + exit 1)
 │        │          │           │         └ 게이트 편입 가능 테마만 run_picks → state/picks/<asof>/<theme>/
 │        │          │           └ ops.ingest.ingest_round → journal 기각 항목 · rejections.yaml · watchlist.yaml · journal-draft-*.yaml
 │        │          └ --provider none(기본) = LLM 을 부르지 않고 사람 논지/직전 thesis 를 찾기만 한다
 │        │            claude_code·anthropic·mock·fixture = 테마별 L3 (테마별 격리)
 │        └ 자격 상위 K + 지정 (자격 < K 면 채우지 않고 적는다)
 └ run_scan(write) — 실패면 중단(exit 1)
```

끝은 **제안과 초안**이다: 진입 초안(`state/theses/<date>/journal-draft-<theme>.yaml`)·미체결 제안
(`positions-proposal.yaml`)까지 만들고 멈춘다. 저널 확정·`positions.yaml` 승격·주문은 사람이 한다.
`--no-write` 면 중간 산출물을 임시 샌드박스에 쓰고 지운다(`_roots`).

### 3.4 `msa run quarterly` (`msa.pipeline.run.run_quarterly`)

실행하지 않고 목록만 찍는다: `msa ops calibration`(`state/calibration/<date>.txt`) ·
`msa ops rejections-update`(기각 대장 r_12m/r_24m → `state/rejections-summary.md`).

### 3.5 스케줄

`msa ops schedule --print-cron|--systemd`(`msa.ops.scheduler`)가 텍스트만 만든다 — 설치는 사람이 한다.
월간 `0 7 1-3 * *` + `msa ops due monthly`, 주간 월 07:30 `msa run weekly`, 일간 평일 18:30
`msa run daily --send`, 분기 1·4·7·10월. 출력에 `PATH=` 줄(`uv`·`claude` 위치)을 넣는다 — cron 의 기본
PATH 로는 일간 판별 단계가 `claude` 를 못 찾는다.

### 3.6 LLM 이 없는 경로와 있는 경로

| 경로 | LLM 호출 |
|---|---|
| `scan` · `picks` · `portfolio-inputs` · `portfolio` · `check` · `journal *` · `backtest *` · `run weekly` · `run quarterly` · `demo` | 없음 |
| `run monthly` | `--provider` 가 `none`(기본)이 아닐 때만 L3 |
| `run daily` | research 단계(기본 켜짐, `claude` 가 PATH 에 있을 때) · audit 단계의 증거 트리아지 |
| `research` · `regime` · `balance` · `stock-notes` · `ops audit-evidence` | 항상 (기본 `claude_code`) |

---

## 4. 패키지 의존과 호출 그래프

### 4.1 진입점

- 콘솔 스크립트 `msa = "msa.cli:main"`(`pyproject.toml`). `msa.cli` 는 typer 앱이고 하위 그룹은
  `data` · `journal` · `ops` · `backtest` · `run` 이다. 계층 모듈은 **명령 함수 안에서 지연 임포트**한다 —
  최상단 임포트는 `msa.config` · `msa.doctor` · `msa.dates` · `msa.errors` · `msa.console` 뿐이다.
- 모든 명령은 `cli_guard` 를 거친다: `msa.errors.MsaError` 의 `exit_code` 로 종료한다 —
  `RefusedInput` 1 · `Rejected` 2 · `ProviderError` 3. `research` 는 `ThesisRejected` → 2, `ProviderError` → 3.
- 케이던스 진입점: `msa.pipeline.run.run_monthly` · `run_weekly` · `run_quarterly` · `run_cadence_check`,
  `msa.pipeline.daily.run_daily`. `msa.demo.run` 은 합성 스토어(`msa.data.schema.create_tables`)를 만들고
  환경변수(`MSA_DUCKDB`·`MSA_STATE`·`MSA_SHARADAR_RAW`)를 임시로 돌린 뒤 `run_daily` 를 부른다.

### 4.2 임포트 방향 (모듈 최상단 + 함수 내 지연 임포트 포함)

```
                                   msa.cli
                                      │ (지연 임포트)
            ┌─────────────────────────┼──────────────────────────────────────┐
            ▼                         ▼                                      ▼
     msa.pipeline.daily ──────▶ msa.pipeline.run ──▶ msa.pipeline.assemble   msa.doctor · msa.demo
            │                         │                     │
            │   ┌─────────────────────┼─────────────────────┤
            ▼   ▼                     ▼                     ▼
   msa.triage  msa.sector       msa.ops.*  ◀───────── msa.l5.* ── (l5.optimize → l3.gates 상수 하나)
       │          │                │  (check → l5.ladders.tier2_rules)
       │          │                │  (rejections·reproduce → l1 읽기 전용)
       ▼          ▼                ▼
   msa.l2 (P2)  msa.l35   msa.l4.* ──────────▶ msa.l1.* ──────▶ msa.data.* ──▶ msa.config · msa.errors
       │          │         │  (features → l1.physical, axes → l1.scoreboard)
       │          │         │
       └──────────┴─────────┴──▶ msa.l3.providers · msa.l3.roles   (LLM 공용 인프라: P2·P3·L3.5 가 빌려 쓴다)
                                       │
   공용: msa.themes · msa.thesis · msa.io · msa.dates · msa.status · msa.coerce · msa.fmt · msa.basis · msa.vendor.*
```

규칙(코드로 확인된 것):

- **아래 계층은 위 계층을 임포트하지 않는다.** `msa.data` 와 `msa.l1` 에는 `msa.l3`·`l4`·`l5` 임포트가 없다.
- **L5 는 L4 를 임포트하지 않는다**(`msa.l5` 머리말) — L4 산출물은 파일 계약(`picks.csv`·`theses/*.yaml`)으로만
  들어온다. L5 가 L1 패널을 쓸 때도 `state/cache/` 파일을 읽는다(`l5.run.load_theme_ew_returns`).
- 계층 간 배선은 `msa.pipeline` 이 맡는다. 다만 **예외가 셋** 있다(§8 의 불일치 참조):
  `l5.optimize → l3.gates.PORTFOLIO_MIN_CONFIDENCE`, `ops.check → l5.ladders.tier2_rules`,
  그리고 `l2.analyst`·`l35.analyst`·`l4.analyst` 가 `l3.providers`·`l3.roles` 를 LLM 인프라로 쓴다.
- `msa.thesis` 는 thesis enum·파일 읽기/쓰기·표류 diff 의 단일 출처다(L3·L5·운영이 공유).

### 4.3 패키지별 핵심 심볼

| 패키지 / 모듈 | 핵심 클래스·함수 | 역할 |
|---|---|---|
| `msa.config` | `paths()` → `Paths` · `REPO_ROOT` · `fred_api_key()` · `MissingApiKey` · `rel()` | 경로·키. `state/` 하위 이름은 `Paths` 속성에만 적는다 |
| `msa.errors` | `MsaError`(1) · `RefusedInput`(1) · `Rejected`(2) · `ProviderError`(3) | 종료 코드의 뿌리 |
| `msa.data.store` | `Store`(read_only) · `etf_prices` · `etf_prices_or_empty` · `ETF_IN_STORE=("SPY",)` · `require_backtest_store` · `store_note` | 스토어 조회 · ETF 벌크 폴백 · 백테스트 차단 |
| `msa.data.schema` | `STORE_SCHEMA` · `STORE_META_TABLE` · `create_tables` | 스토어 계약(합성·무료 스토어가 같은 모양을 만든다) |
| `msa.data.universe` | `common_stock` · `drop_secondary_class` · `audit_delisted_included` · `audit_duplicate_membership` · `UniverseResult` | 보통주 유니버스·커버리지 감사 (제외 수를 반환값으로) |
| `msa.data.pit` | `first_reported_quarterly_sql` · `ttm_window_sql` · `pit_quarterly` · `add_ttm` · `latest_fresh_rows` | 최초 보고분·TTM 의 단일 구현 |
| `msa.data.fred` | `FredClient` · `L1_SERIES` · `l1_series()` | FRED/ALFRED 어댑터 |
| `msa.data.edgar` | `EdgarClient` · `quarterly_fundamentals` · `split_adjust` · `FIELDS` · `sec_user_agent` | EDGAR companyfacts → ARQ 행 (CLI 미연결) |
| `msa.themes` | `load_themes` → `ThemeSet`/`Theme` · `assign_members` · `membership_from_store` | `state/themes.yaml` 134 테마 정본 |
| `msa.l1` | `scan.run_scan`·`prepare_inputs`·`write_scan_snapshot` · `panel.build_panel` · `fundamentals.build_fund_panel` · `physical.load_physical` · `blocks.compute_indicators` · `scoreboard.build_scoreboard`/`Scoreboard` · `cache.FingerprintCache` · `backtest`·`structures` | L1 스캔과 그 관문 |
| `msa.l3` | `contracts.assemble_inputs`/`ResearchInputs`/`BearInputs` · `pipeline.run_research` · `roles` · `gates.apply_gates` · `schema.validate_thesis`/`ThesisRejected` · `providers.make_provider`/`LLMProvider`/`AnthropicProvider`/`MockProvider`/`FixtureProvider` · `claude_code.ClaudeCodeProvider` · `evidence_audit.audit_thesis` · `evidence_triage.run_triage` | 판별기와 LLM 인프라 |
| `msa.l35` | `analyst.run` · `balance.validate`/`rotation`/`write` | 수급 조사 |
| `msa.l2` (P2, L2′) | `analyst.run` · `regime.REGIME_TILT`/`validate`/`latest`/`write` | 주간 매크로 레짐 |
| `msa.l4` | `picks.run_picks` · `features` · `axes`(하드 제외·S/T/M) · `barbell` · `risk`(P4 집중 경고) · `analyst`(P3 종목 노트, LLM) · `backtest`·`structures` | 명단 |
| `msa.l5` | `run.run_portfolio`/`cluster_caps_from_args` · `inputs.load_inputs` · `risk` · `optimize` · `ladders` · `plan.render_plan` · `positions` | 포트 제안 |
| `msa.triage` | `TRIAGE_WEIGHTS` · `PARTITION_*` · 점수 함수 | 읽는 순서 |
| `msa.sector` | 관문 6개 · `BALANCE_PASS` | 섹터 관문 체인 |
| `msa.ops` | `check.run_check`/`StorePriceSource` · `alerts.deliver`/`assert_wording_ok`/`FORBIDDEN_WORDING` · `journal.write_record`/`verify_append_only`/`install_hook`/`TEMPLATES` · `ingest.ingest_round` · `state_files` · `scheduler.cron_lines`/`systemd_units`/`is_due` · `calibration` · `rejections` · `reproduce` · `resolutions` · `readme_block` · `charts` | 운영 |
| `msa.pipeline` | `run.run_monthly`/`run_weekly`/`run_quarterly`/`select_themes`/`run_cadence_check` · `daily.run_daily` · `assemble.assemble_inputs` | 케이던스 배선 |
| `msa.basis` | `BASES` · `Citation` · `NoBasis` · `weakest_links` | 상수 근거 레지스트리 (`msa ops why`, `docs/24`) |
| `msa.vendor` | `overfitting`·`taa_signals`(portfolio-research) · `redflags`·`telegram`·`scheduler`(fin-checkup) · `vcp`(momentum) | 복사본(헤더에 출처) |
| 공용 | `msa.io`(`write_snapshot`·`dir_lock`·YAML) · `msa.dates` · `msa.status` · `msa.coerce` · `msa.fmt` · `msa.console` · `msa.doctor` · `msa.demo` | — |

---

## 5. 외부 의존

### 5.1 네트워크 API

| 대상 | 코드 | 인증 | 언제 호출되나 | 없으면 |
|---|---|---|---|---|
| **FRED / ALFRED** `https://api.stlouisfed.org/fred` | `msa.data.fred.FredClient` · `msa.l1.physical.fetch_fred_to_cache` | `FRED_API_KEY` | `data fred-fetch` · `data fred-lag` · `scan`/`picks` 가 캐시에 없는 시리즈를 만날 때(`--no-fetch` 로 끔) | 축 1 실물 참조·CPI 가 `data_missing` |
| **SEC EDGAR** `https://data.sec.gov` | `msa.data.edgar.EdgarClient` (초당 8건 간격) | `MSA_SEC_USER_AGENT`(이름+이메일) | **아직 어떤 CLI 명령도 부르지 않는다** (`docs/28` §7 2단계까지) | `SecUserAgentMissing` |
| **Claude Code CLI** (`claude` 하위 프로세스) | `msa.l3.claude_code.ClaudeCodeProvider` — `--allowed-tools "WebSearch WebFetch"`, 중립 작업 디렉터리(`mkdtemp`), 자식 환경에서 `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN` 제거 | 구독 로그인 | `--provider claude_code`(기본): research·regime·balance·stock-notes · run daily 의 research · 증거 트리아지 | `ProviderError`/단계 skipped |
| **Anthropic Messages API** (`anthropic` SDK) | `msa.l3.providers.AnthropicProvider` + 서버 도구 `web_search_20260209`(`AnthropicWebSearch`) | `ANTHROPIC_API_KEY` 또는 `ant auth login` 프로필 | `--provider anthropic` | 인증 오류(exit 3) |
| Mock / Fixture | `MockProvider` · `FixtureProvider`(`tests/fixtures/l3/` 또는 `--fixtures`, 녹화는 `--record`) | 없음 | `--dry-run` · `--provider fixture` | — |
| **증거 원문 URL** (임의 웹) | `msa.l3.evidence_audit.http_fetch` (httpx, 리다이렉트 추적) | 없음 | run daily audit 단계 · `ops audit-evidence` | 항목이 `unreachable` |
| **Telegram Bot API** `https://api.telegram.org/bot<token>/sendMessage` | `msa.vendor.telegram.TelegramNotifier` ← `msa.ops.alerts.deliver` | `MSA_TELEGRAM_TOKEN`·`MSA_TELEGRAM_CHAT_ID` | `run daily --send` · `run weekly --send` · `check`(기본 발신, `--no-send` 로 끔) | `not_configured`, `alerts.json` 만 남김 |

LLM 모델 배치(`msa.l3.providers`): 구독 경로 `SUBSCRIPTION_MODELS` = 전 역할 `claude-sonnet-5`
(bear·referee effort high), 크레딧 경로 `HAIKU_ONLY` = `claude-haiku-4-5` 만 허용(`enforce_api_credit_models`가
다른 모델을 거부). Sharadar·yfinance·Alpaca 는 이 저장소가 직접 부르지 않는다(yfinance·Alpaca 는 `docs/28`
계획에만 있다).

### 5.2 DuckDB 스토어 (`MSA_DUCKDB`, 읽기 전용)

계약은 `msa.data.schema.STORE_SCHEMA` 이고 `tests/test_store_contract.py`(`data` 마커)가 실제 스토어와 대조한다.

| 테이블 | 주요 열 | 읽는 곳 | 비고 |
|---|---|---|---|
| `prices` | ticker·date·close(분할+배당 조정)·closeunadj·volume·mcap·ev(달러)·open·high·low·dividends·short_interest | `l1.panel` · `l1.fundamentals` · `l4.features` · `ops.check.StorePriceSource` · 백테스트 | ETF 는 SPY 뿐(`ETF_IN_STORE`). `short_interest` 100% null |
| `fundamentals` | ticker·calendardate·datekey·dimension(ARQ 뿐)·재무 44열 | `l1.fundamentals` · `l4.features` · `l3.contracts.members_from_store` (PIT 는 `msa.data.pit`) | 재보고 빈티지 없음 — 금액은 PIT 아님(`docs/08` §4.1) |
| `tickers` | ticker·category·industry·sector·siccode·is_delisted·… | `msa.themes` 구성원 배정 · `data.universe` | 보통주 6 category |
| `actions` | ticker·date·action·value·… | `l1.fundamentals`(E 블록 진입·퇴출) · 폐지 포함 감사 | 미래 날짜 split 존재 |
| `insiders` · `institutions` · `sp500` | — | 점수에 쓰지 않는다(`l4.features` 가 미사용으로 기록) | — |
| `estimates` | — | 쓰지 않는다 | 0행(`EMPTY_TABLES`) |
| `store_meta` (선택) | key·value (`source`·`min_tickers`·`price_provider`·`survivorship_free`) | `Store.meta` → `store_note`(리포트 머리) · `require_backtest_store` | Sharadar 스토어에는 없다. 합성 데모는 `source=synthetic` |

### 5.3 로컬 파일시스템

| 경로 | 무엇 | 쓰는 곳 | git |
|---|---|---|---|
| `~/data/us_micro.duckdb` (`MSA_DUCKDB`) | 스토어 | 외부 적재 | 저장소 밖 |
| `~/data/sharadar/` (`MSA_SHARADAR_RAW`) | 벤더 벌크. `raw/funds.csv.zip` 또는 `funds.csv.zip` 을 ETF 가격으로 읽는다(`etf_prices`) | 외부(quant-airflow DAG) | 저장소 밖 |
| `state/themes.yaml` | 테마 134개 정본 (`industry_match`·`include/exclude_tickers`·`cycle_class`·`etf_proxy(_alt)`·`physical_ref`·`correlation_cluster`·`min_constituents`) | 사람 | **커밋** |
| `state/cases/cases.yaml` | L5 케이스 스터디 표 (본문은 `docs/cases/*.md`) | 사람 | 커밋 |
| `state/physical/fred/<SYMBOL>.csv`·`.meta.json` | FRED 캐시 (17 시리즈) | `data fred-fetch` · scan 자동 받기 | 커밋 |
| `state/physical/manual/<SYMBOL>.csv` | 사람이 갱신하는 실물 시계열 (`physical_ref.source: manual`) | 사람 | 디렉터리는 커밋(지금은 `README.md` 하나뿐 — csv 가 없어 manual 테마는 `data_missing`) |
| `state/fixtures/<theme>/<role>.json` | L3 녹화 응답 (`--record`) → `--provider fixture` 재현 | `research --record` | 커밋 |
| `state/evidence_resolutions/<theme>.yaml` | 증거 처리 대장 (append-only, `ops.resolutions.append`) | 사람 | **일부러 커밋**(`.gitignore` 주석) |
| `state/audits/<date>/` | `ops audit-evidence` 산출 | 명령 | 커밋(무시 목록에 없다) |
| `state/positions.yaml` · `watchlist.yaml` · `rejections.yaml` · `rejections-summary.md` | 보유·관찰 목록·기각 대장 | 사람 · `ops ingest-theses` · `ops rejections-update` | 무시 목록에 **없다** |
| `state/cache/` | L1 패널·재무·지표 parquet(`FingerprintCache`) · ETF 벌크 사이드 캐시 | scan | gitignore |
| `state/scans/` · `theses/` · `picks/` · `portfolio/` · `portfolio_inputs/` · `checks/` · `daily/` · `runs/` · `calibration/` · `logs/` · `backtests/` · `regime/` · `stock_notes/` · `balance/` | 실행·LLM 산출 | 각 명령 | gitignore |
| `journal/` (저장소 루트, `MSA_STATE` 와 무관) | 결정 저널 `.md` + thesis 스냅샷 | `msa journal new` · `ops ingest-theses` | 커밋 (append-only) |
| `docs/cases/*.md` | L3 few-shot 케이스 본문 (`Paths.case_studies`) | 사람 | 커밋 |

`state/` 는 대부분 gitignore 라서 워크트리에는 theses·balance·daily·scans 가 없다 — 이전 산출물을 읽는
실행은 본 체크아웃에서 돌린다(`CLAUDE.md`).

---

## 6. 환경변수

`src/` 와 `scripts/` 에서 `os.environ` · `environ.get` · `_env_path` 를 전부 찾은 결과다(`getenv` 사용처는 없다).
경로 변수는 `msa.config.paths()` 가 **호출 시점에** 읽는다(테스트가 `monkeypatch.setenv` 로 갈아끼울 수 있게).

**이름은 `src/msa/settings.py` 한 곳에 있다** (`ENV_*` 상수, 전체 목록 `ENV_NAMES` — `docs/29`). 아래 "읽는 곳"은
그 상수와 `env_value()` 로 읽는다. 한 시점의 스냅샷이 필요하면 `msa.settings.load_settings()` 가 전부를
타입 있는 `Settings` 로 돌려준다(비밀 필드는 `repr` 에 나오지 않는다). 경로·FRED 이름은 가장 아래 계층인
`msa.config` 에 정의되고 `settings` 가 다시 내보낸다. 이 표와 `ENV_NAMES` 가 어긋나거나 `src/msa/` 에
`os.environ.get("<이름>")` 리터럴이 다시 생기면 `tests/test_settings.py` 가 실패한다.

| 이름 | 읽는 곳 | 기본값 | 필요한 명령 | 비밀 |
|---|---|---|---|---|
| `MSA_DUCKDB` | `src/msa/config.py` `paths()` | `~/data/us_micro.duckdb` | 스토어를 읽는 명령 전부 — `data status/audit` · `scan` · `picks` · `research`(`--no-store` 면 생략) · `check` · `run daily/weekly/monthly` · `backtest *` | 아니오 |
| `MSA_STATE` | `src/msa/config.py` `paths()` (데모·`scripts/demo.py`·`l4/backtest.py` 워커가 임시로 덮어쓴다) | `<repo>/state` | 모든 명령 (`journal/` 과 `docs/cases/` 는 이 값을 따르지 않는다) | 아니오 |
| `MSA_SHARADAR_RAW` | `src/msa/config.py` `paths()` → `msa.data.store.etf_prices` | `~/data/sharadar` | `scan`(ETF 프록시·SPY 폴백) · `picks`(`--no-physical` 아니면) · `data status --etf` | 아니오 |
| `FRED_API_KEY` | `src/msa/config.py` `fred_api_key()` · `src/msa/doctor.py` `_check_fred` (데모는 지운다) | 없음 | `data fred-fetch` · `data fred-lag`(필수) · `scan`/`picks` 의 캐시 미스 자동 받기(선택) | **예** |
| `ANTHROPIC_API_KEY` | `src/msa/cli.py` `research`(경고) · `src/msa/doctor.py` `_check_llm` · `anthropic.Anthropic()`(SDK 가 읽음) · `src/msa/l3/claude_code.py` `_child_env`(자식에서 **지운다**) | 없음 | `--provider anthropic` 의 research·regime·balance·stock-notes·run monthly | **예** |
| `ANTHROPIC_AUTH_TOKEN` | 위와 같은 곳 | 없음 | 위와 같음(대안 인증) | **예** |
| `MSA_L3_MODEL_TOP` | `src/msa/l3/claude_code.py` `ClaudeCodeProvider.__init__` · `src/msa/l3/providers.py` `ModelConfig.from_env` | `claude-sonnet-5` (구독 경로) | `--provider claude_code` 의 bear·referee 모델 덮어쓰기 | 아니오 |
| `MSA_L3_MODEL_STANDARD` | 위와 같은 곳 | `claude-sonnet-5` | `--provider claude_code` 의 bear·referee 외 역할(supply·catalyst·`macro_strategist`·`balance_analyst`·`stock_analyst`·증거 트리아지) 모델 | 아니오 |
| `MSA_TELEGRAM_TOKEN` | `src/msa/vendor/telegram.py` `telegram_config` | 없음 | `run daily --send` · `run weekly --send` · `check`(기본 발신) | **예** |
| `MSA_TELEGRAM_CHAT_ID` | `src/msa/vendor/telegram.py` `telegram_config` | 없음 | 위와 같음 (둘 다 있어야 발신) | 아니오(식별자) |
| `MSA_SEC_USER_AGENT` | `src/msa/data/edgar.py` `sec_user_agent` | 없음 (저장소가 기본값을 두지 않는다, `@` 필수) | 현재 CLI 명령 없음 — `EdgarClient` 를 쓰는 무료 스토어 적재(계획) | 아니오(연락처 — 커밋하지 않는다) |

참고: `msa ops schedule` 은 환경변수를 읽지 않고 **만든 순간의** `uv`·`claude` 위치로 `PATH=` 줄을 쓴다.

---

## 7. 구조가 강제하는 불변식 (`CLAUDE.md` §1–§8)

| § | 규칙 | 코드가 막는 곳 |
|---|---|---|
| 1 | 탐색으로 가중치를 정하지 않는다 | 상수는 선언값 + 근거: `msa.basis.BASES`(`Citation`·`NoBasis`), `tests/test_basis.py` 가 값과 근거의 동시 수정을 강제. 조회 `msa ops why`. 백테스트는 판정만 하고 값을 되먹이지 않는다(`msa.vendor.overfitting` DSR·PBO). 구조 변경은 사전 등록 문서(`docs/12`·`14`·`15`·`17`·`25`·`26`·`28`) |
| 2 | 조용한 절단 금지 | 미분류 시총 ≥5% 면 스캔 중단(`l1.scan.prepare_inputs`) · 제외 수를 반환값으로(`data.universe.UniverseResult`) · `Store` 의 `ShortRead`·`SchemaDrift` · 단계별 `StepResult` 보고 · 키 없으면 `MissingApiKey` · 크레딧 경로의 모델 다운그레이드 대신 거부(`enforce_api_credit_models`) |
| 3 | 출처 없는 에이전트 주장은 저장 안 됨 | `l3.schema` `R_EVIDENCE_EMPTY`·`R_EVIDENCE_FUTURE`, 축 판정의 `evidence_refs` 필수. P2·L3.5·P3 의 `validate()` 도 같은 계약 |
| 4 | 에이전트는 테마만, 종목은 코드가 | L4 전 과정 결정론(`l4.picks`·`axes`). P3 는 `l4.analyst.candidates()` 가 정한 구획 I-A 종목만 받는다. L3 역할은 `WebSearch`·`WebFetch` 외 도구 금지(`claude_code.DENIED_TOOLS`) |
| 5 | 무효화 조건 없는 논지는 저장 불가 | `l3.schema` `R_INVALIDATIONS_EMPTY`, 관측 가능성·`action ∈ exit|halve|freeze_ladder` 검사 |
| 6 | 저널 append-only | `ops.journal.write_record` 가 기존 파일 덮어쓰기 거부 · `verify_append_only`(`msa journal verify`, `scripts/journal-precommit.sh`, `.pre-commit-config.yaml`) · Claude Code PreToolUse 훅 `.claude/hooks/journal-guard.sh`. `ops.resolutions.append` 도 같은 규약. CI 는 이 검사를 돌리지 않는다 |
| 7 | 성과 수치 광고 금지 | 백테스트 산출은 rank-IC·스프레드·DSR·PBO(`l1.backtest`·`l4.backtest`). 다이제스트 머리 `HONESTY_HEADER`(`pipeline.daily`) |
| 8 | 투자 조언 아님, 자동 주문 없음 | 주문 코드 없음. 알림 문구는 `ops.alerts.assert_wording_ok`(`FORBIDDEN_WORDING`) + `FOOTER`. L5 는 `positions.yaml` 을 쓰지 않는다(`--emit-positions` 는 제안 파일만). 월간은 진입 **초안**에서 멈춘다(`ops.ingest`) |
| PIT | 백테스트 경로는 PIT 전부 | `msa.data.pit` 단일 구현(최초 보고분 · TTM 4분기 전부 · 신선도). L1·L4 는 두 경로 모두 엄격한 PIT 로 통일했다(`l4/features.py` 머리말). 생존 편향 스토어로는 백테스트 거부(`require_backtest_store`) |

---

## 8. 문서와 코드가 어긋나는 지점 (2026-12-07 확인)

이 목록은 이 문서를 쓰며 코드와 대조해 찾은 것이다. 고칠 때는 코드가 아니라 문서가 틀린 경우가 대부분이다.

1. **README 블록 갱신이 매번 건너뛰어진다.** `CLAUDE.md` 는 `msa run daily` 가 `README.md` 의
   `<!-- MSA:LATEST -->` 블록을 다시 쓴다고 적지만, 마커는 지금 `docs/guide.md`·`docs/guide.en.md` 에만 있고
   `README.md` 에는 없다. `pipeline.daily._update_readme` 의 기본 대상은 `REPO_ROOT/README.md` 라서
   `MarkerMissing` → readme 단계 `skipped` 다. 결과적으로 guide 의 블록도 자동 갱신되지 않는다.
2. **일간 실행에 LLM 단계가 있다.** `docs/00` §3 개정 절은 "`msa run daily` 에는 research 단계가 아예 없다"
   고, `pipeline/daily.py` 머리말은 "LLM 은 부르지 않는다 — 전 단계가 결정론이다" 라고 적는다. 코드의
   `DAILY_STEPS` 에는 `research`(기본 켜짐, `claude_code`)와 `audit`(증거 트리아지 LLM)이 있다.
3. `msa.l4` 패키지 머리말 "전 과정 결정론. LLM 없음" — 같은 패키지의 `l4/analyst.py` 는 P3 LLM 분석가다.
4. `msa.ops` 머리말 "L3~L5 패키지를 import 하지 않는다" — `ops/check.py` 가 `msa.l5.ladders.tier2_rules` 를
   임포트한다. `msa.pipeline` 머리말 "계층 패키지(l4·l5·l3)는 서로 임포트하지 않는다" — `l5/optimize.py` 가
   `msa.l3.gates.PORTFOLIO_MIN_CONFIDENCE` 를 임포트한다.
5. `docs/08` §1 "ETF 프록시 — SFP 우선, 없으면 yfinance": yfinance 는 의존성에도 코드에도 없다. `docs/08` §5 의
   vendoring 목록(`sharadar.py`·`store.py`·`schema.py`·`provider.py`)도 `src/msa/vendor/` 에 없다.
6. `docs/18` §6·§7 과 `cli.py` `_echo_store_lag`·`_echo_required_tickers` 는 Sharadar 일간 증분
   (`opt-factor ingest`)을 안내한다 — 구독은 2026-09-14 에 해지됐다(`CLAUDE.md`).
7. `docs/28` §3 은 `MSA_SEC_USER_AGENT` 가 없으면 `msa doctor` 가 알려 준다고 적지만 `doctor.diagnose` 에는
   그 점검이 없다(적재 명령이 아직 없으므로 계획 단계의 서술이다).
8. `CLAUDE.md` PIT 절은 "각 지표가 어느 쪽인지·어느 경로에서 호출됐는지를 `src/msa/data/pit.py` 가 명시한다"
   고 적지만, `pit.py` 는 규칙 하나(최초 보고분·TTM)만 구현하고 지표·경로별 선언은 없다. L1·L4 는 분기를 두지
   않고 양쪽 경로 모두 엄격한 PIT 를 쓴다.
9. `ops/scheduler.py` 월간 Job 설명은 "L0 적재 → …" 로 시작하지만 `run_monthly` 는 스캔부터다. 같은 파일은
   월간 cron 에 `--provider anthropic` 을 붙이라고 안내하는데, `CLAUDE.md` 는 LLM 단계 기본을 `claude_code` 로 둔다.
10. `docs/cli-reference.md` 에 없는 것: `msa version` · `ops why` · `ops audit-evidence` · `journal template` ·
    `run daily --no-audit/--no-readme/--no-research` · `run weekly --send` · `scan --no-fetch` · `picks --no-fetch` ·
    `research --record/--decision-date/--no-store/--fixtures`. `run monthly --provider` 목록에 `claude_code` 가 빠졌다.
11. 사소한 것: `run_quarterly` 독스트링 "세 명령"(실제 둘) · `msa.l3` 머리말의 `contracts` "거시 상태"(L2 제거 뒤
    없음) · `state/audits/` 경로를 `Paths` 가 아니라 `cli.py` 가 직접 만든다 · `.gitignore` 의 `state/macro/` 는
    쓰는 코드가 없다 · 보유 내역인 `state/positions.yaml` 이 무시 목록에 없다.
