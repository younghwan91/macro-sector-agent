# ROADMAP — 엔지니어링·품질 부채

> **범위.** 이 문서는 코드 품질·운영 신뢰성·CI 의 남은 일을 다룬다. 리서치 단계(M0~M8 마일스톤, 관문,
> 사전 등록)는 [`docs/11-roadmap.md`](docs/11-roadmap.md) 가 다루며, 이 문서는 그것을 바꾸지 않는다.
> 두 문서가 어긋나 보이면 리서치 순서는 `docs/11` 이 정한다.
>
> **출처.** 정적 감사 [`AUDIT_MASTER.md`](AUDIT_MASTER.md)(부록 A 버그·보안, 부록 B 성능·데드 코드),
> [`ARCHITECTURE.md`](ARCHITECTURE.md) §8(문서–코드 불일치), 그리고 같은 감사 라운드의 파일별 리뷰에서 나온
> 후속 항목(아래 `F` 번호). 이 문서도 코드를 실행하지 않고 읽어서 썼다.
>
> **줄 번호**는 `origin/main` @ `dea2018`(PR #32 병합 뒤) 기준으로 다시 확인했다. AUDIT_MASTER 의 줄 번호
> (`da73876` 기준)와 다를 수 있다. 행에 "미확인" 이라고 적은 것은 이 문서를 쓰며 코드에서 다시 찾지 못했거나
> 영향 범위를 확인하지 못한 것이다.
>
> **이 문서가 하지 않는 것.** 가중치·임계값을 바꾸자는 제안은 없다(`CLAUDE.md` §1). 아래의 "고칠 방향" 은
> 표시·보고·실패 처리를 고치는 것이고, 판정 상수(`msa.basis`)는 그대로 둔다. 성과 수치도 쓰지 않는다(§7).

## 1. 우선순위 범례

| 등급 | 뜻 | 언제 |
|---|---|---|
| **P0** | 오늘 돌고 있는 기본 경로(`run daily`·`run monthly`·`check`·`ops ingest-theses`)에서 판정·사람 기록을 조용히 틀리게 하거나 잃게 하는 것, 또는 블록 하나의 오류가 실행 전체를 죽이는 것 | 다음 PR 들 |
| **P1** | 계약 위반(종료코드·§2 보고), 입력이 생기면 바로 터지는 잠복 결함(보유 점검 경로 등), 백테스트 정직성(PIT·DSR 시도 수), 설치 불가 | P0 다음 |
| **P2** | 견고성(재시도·잠금·가드), 성능, 문서–코드 불일치 | 여유가 있을 때 묶어서 |
| **P3** | 데드 코드, `scripts/` 린트, 사소한 문서 | 손이 갈 때 |

"규칙" 열은 `CLAUDE.md` 의 절대 규칙 번호다. "이슈" 열은 이슈를 만든 뒤 채운다.

## 2. P0 — 기본 경로의 조용한 오류 (8)

| id | 문제 | 위치 | 고칠 방향 | 규칙 | 이슈 |
|---|---|---|---|---|---|
| F10 | 일일 실행의 트리아지 뒤 블록(`_balance_block` 두 번째 루프, `build_triage_block`, `_risk_block`, `_sector_block`, `build_digest_alert`)이 가드 없이 돈다. 하나가 예외를 내면 `run_daily` 전체가 터져 `daily-run.json`·README 블록·텔레그램이 모두 남지 않는다 | `src/msa/pipeline/daily.py:1798-1815`, `:1407`, `:1860` | 앞 단계처럼 블록마다 `try` → `StepResult("…", "failed", …)` 로 보고하고, `_write_daily_run` 을 `finally` 에서 부른다 | §2 | [#34](https://github.com/younghwan91/macro-sector-agent/issues/34) |
| A-M5 · F11a | 사람 대장·상태 파일 쓰기가 원자적이지 않다(`dump_json`/`dump_yaml` → `save_positions`·`save_watchlist`·`save_rejections`, 증거 처리 대장, `last_run.json`, 저널 스냅샷). 중간에 끊긴 YAML 목록은 행이 적은 채로 *파싱되고*, append-only 검사가 그 잘린 판을 "이전" 으로 삼는다 | `src/msa/io.py:97`, `:112` · `src/msa/ops/resolutions.py:101` · `src/msa/vendor/scheduler.py:64` · `src/msa/ops/journal.py:711-712` | `io` 에 tmp + `os.replace` 헬퍼 하나를 두고 모든 쓰기를 그리로 보낸다(`l4/features.py`·`data/store.py` 에 이미 같은 패턴이 있다) | §2 · §6 | [#35](https://github.com/younghwan91/macro-sector-agent/issues/35) |
| F9 | `ops ingest-theses` 가 기각 대장을 저장한 뒤 저널을 쓴다. 그 사이에 죽으면 재실행이 `(theme, asof)` 행을 보고 건너뛰어 저널 기각 항목이 영영 생기지 않는다. 같은 명령이 사람이 고친 진입 초안(`draft_*.yaml`)을 덮어쓴다 | `src/msa/ops/ingest.py:589-592`, `:466`, `:565` | 재실행 때 "대장 행은 있는데 저널 파일이 없음" 을 감지해 저널만 쓴다. 초안은 이미 있으면 쓰지 않고 보고한다(`x` 모드) | §6 · §2 | [#36](https://github.com/younghwan91/macro-sector-agent/issues/36) |
| F19 | 증거 관문 ③ 의 `resolved_ids` 에 `unresolvable` 판정까지 들어가, 사람이 "판단 못 함" 이라 적은 증거도 처리된 것으로 관문을 통과한다. `ops/resolutions.py` 머리말은 "`unresolvable` 은 아무것도 하지 않는다 — 사람이 시간을 썼다는 사실이 증거를 검증하지는 않는다" 고 적어 서로 어긋난다. 테스트 `test_evidence_gate_passes_when_ledger_covers_every_unresolved_id` 가 지금 동작을 고정한다. 대장을 못 읽으면 `(0, set())` 로 내려가 같은 쪽으로 기운다 | `src/msa/sector.py:270`, `:177-190`, `:262-266` · `tests/test_sector_gates.py` | 관문 ③ 의 뜻("처리됨" 인가 "확인됨" 인가)을 먼저 정한다. 머리말을 따르면 `resolved_ids` 는 `confirmed`·`refuted` 만 세고, 대장 읽기 실패는 관문 `미확인` 으로 돌리며, 테스트를 새 계약으로 바꾼다 | §3 · §2 | [#37](https://github.com/younghwan91/macro-sector-agent/issues/37) |
| A-M7 | 트리아지 R 계수가 `asof` 와 나이를 보지 않고 가장 최근 레짐 파일을 쓴다. 과거 `--asof` 실행은 미래 레짐을 읽고(look-ahead), 오늘 실행은 몇 주 묵은 레짐을 현재처럼 쓴다. 자유 형식 `--week`(`2026-W9`)는 정렬을 깬다 | `src/msa/pipeline/daily.py:1269` · `src/msa/l2/regime.py:131` · `src/msa/cli.py` `regime --week` | `latest(root, asof=…)` 로 `asof` 이전 주만 고르고, 나이를 다이제스트에 적는다. `week` 를 `^\d{4}-W\d{2}$` 로 검증한다. 허용 나이를 정한다면 선언 상수로 둔다 | PIT · §1 · §2 | [#38](https://github.com/younghwan91/macro-sector-agent/issues/38) |
| F14 | `msa regime --dry-run`·`msa balance --dry-run` 이 `--no-write` 없이는 합성 문서를 실제 경로에 쓴다. 레짐은 `latest()` 가 합성 문서를 골라 실제 판정을 가리고(계수 전부 1.0), 수급 합성 문서는 `_balance_block`·`sector.py` 가 거르지 않아 관문 ④ 를 오염시킨다 | `src/msa/cli.py:701`, `:871` · `src/msa/pipeline/daily.py` `_balance_block` | `--dry-run` 은 쓰기를 끈다(또는 임시 디렉터리에 쓴다). 읽는 쪽도 `synthetic: true` 문서를 건너뛰고 센다 | §2 | [#39](https://github.com/younghwan91/macro-sector-agent/issues/39) |
| F13 | `portfolio-inputs` 조립이 출력 디렉터리를 비우지 않는다. 같은 `asof` 로 다시 돌려 편입 테마가 줄면 앞 실행의 `theses/*.yaml` 이 남고, `load_theses` 가 디렉터리 전체를 읽어 L5 입력에 섞인다 | `src/msa/pipeline/assemble.py:649-656` · `src/msa/l5/inputs.py:370` | 새 디렉터리에 쓰고 `os.replace` 로 바꾸거나, `theses/` 를 먼저 비운다. 남은 파일이 있으면 세어 보고한다 | §2 | [#40](https://github.com/younghwan91/macro-sector-agent/issues/40) |
| A-M11 | `msa check`(그리고 일일 실행의 점검 단계)가 텔레그램 전송이 실패해도 폴링 성공을 기록한다. 다음 실행의 조회 창이 1일로 줄어 "그 사이 발동" 배너가 사라진다 | `src/msa/pipeline/run.py:1275-1279` · `src/msa/cli.py:1356-1370` | `dres.status` 가 `FAILED`·`PARTIAL` 이면 `mark_polled()` 를 부르지 않는다(`vendor/scheduler.py` 머리말의 계약) | §2 | [#41](https://github.com/younghwan91/macro-sector-agent/issues/41) |

## 3. P1 — 계약 위반·잠복 결함·백테스트 정직성 (21)

| id | 문제 | 위치 | 고칠 방향 | 규칙 | 이슈 |
|---|---|---|---|---|---|
| F8 | `TP_MET` 알림이 사람이 쓴 `t.condition` 을 본문에 싣는데 `agent_prose` 가 이 종류를 원문으로 빼 주지 않는다. 조건 문구에 금지 표현이 있으면 `WordingViolation` 이 `run_check` 를 통째로 멈추고, `deliver` 의 "파일 먼저" 약속도 깨진다 | `src/msa/ops/check.py:540` · `src/msa/ops/alerts.py:117-130` | `agent_prose` 에 `TP_MET` 의 `condition`·`detail` 을 넣는다. 알림 하나의 문구 위반은 그 알림만 막고 나머지는 쓴다 | §8 · §2 | [#42](https://github.com/younghwan91/macro-sector-agent/issues/42) |
| A-M1 · A-M2 | 보유 점검의 가격 창이 짧다. 러너 트레일링 고점이 400일 창에서 잘리고, DSL `drawdown_from_high` 는 선언한 `lookback_days` 보다 짧은 이력으로 조용히 계산된다(`price_below`/`price_above` 는 "평가 불가" 를 돌려준다). `positions.yaml` 이 생기면 발현된다 | `src/msa/ops/check.py:96`, `:445` · `:186` | 창을 가장 오래된 보유의 `opened_at` 부터로 잡는다. 이력이 `lb` 보다 짧으면 "평가 불가" 를 돌려준다 | §2 | [#43](https://github.com/younghwan91/macro-sector-agent/issues/43) |
| F1 | macOS 에서 `uv sync --frozen` 이 실패했다(PR #28 CI, cvxpy 의존 `sparsediffpy==0.3.0` sdist 빌드 실패). 그 뒤 macOS 잡은 6526acf 에서 빠졌다. **원인 미확인:** `uv.lock` 에는 `sparsediffpy 0.3.0` 의 cp312~cp314 macOS 휠(universal2·x86_64)이 있어 "macOS 휠 없음" 과 맞지 않는다 — 러너의 Python 버전·아키텍처를 먼저 본다 | `uv.lock:1521-1540` · `.github/workflows/ci.yml` | 원인 확인 → 잠금 조정(cvxpy·sparsediffpy 버전 또는 Python 고정) → macOS quickstart 잡 복귀 | — | — |
| A-M8 | `AnthropicProvider` 가 SDK 예외를 감싸지 않아 속도 제한·연결 오류가 종료코드 1(입력 거부)로 나간다. 운영 규칙은 3(제공자 오류, 재시도) | `src/msa/l3/providers.py:438` | SDK 예외를 `ProviderError` 로 감싼다 | — | — |
| A-M9 | `ClaudeCodeProvider` 가 프롬프트 전체를 argv 로 넘기고 `OSError` 를 감싸지 않는다. 심판 프롬프트가 OS 명령줄 한도를 넘으면 앞 역할 호출을 다 쓴 뒤 종료코드 1 로 죽는다(SUSPECTED — 크기 의존) | `src/msa/l3/claude_code.py:266-285`, `:303` | 프롬프트를 stdin 으로 넘기고 `OSError` 를 `ProviderError` 로 감싼다 | — | — |
| A-M4 | 같은 날 `--suffix` 저널 항목이 원본보다 앞에 정렬돼(`-` < `.`) 옛 항목이 "최신" 이 된다. `check` 의 이전 상태·`list_snapshots`·`thesis_drift` 가 같은 순서를 쓴다 | `src/msa/ops/journal.py:745`, `:671` | 정렬 키를 (날짜, 원본 먼저, 접미사 순번)으로 두거나 front matter 에 `seq` 를 둔다 | §6 | — |
| A-M6 | FRED CSV·L1 패널·지표 캐시를 제자리에 쓴다. 쓰다 끊긴 FRED 캐시는 짧은 시계열로 계속 쓰이고(`read_fred_cache` 는 새로 받지 않는다), 동시 `msa scan` 두 개가 같은 경로를 쓴다 | `src/msa/l1/physical.py:102`, `:152` · `src/msa/l1/scan.py` 캐시 쓰기 · `src/msa/l1/panel.py` `save` | P0 의 원자적 쓰기 헬퍼를 캐시에도 쓴다 | §2 | — |
| F12 | systemd 타이머가 `Persistent=true` 로 놓친 실행을 다음 부팅에 따라잡지만, `ops due monthly` 는 "그 달 첫 평일" 만 통과시킨다. 첫 평일에 기계가 꺼져 있었으면 월간 실행이 조용히 건너뛰어진다 | `src/msa/ops/scheduler.py:213`, `:104` | 따라잡기 실행을 허용하는 규칙(예: 이번 달 월간 기록이 없으면 통과)을 두거나, 거부할 때 "놓침" 을 기록·알린다 | §2 | — |
| F15 | `regime.validate` 가 `cycle_class` 8칸을 다 요구하지 않는다. 빠진 칸은 계수 1.0 이 되어 명시적 `neutral`(0.85)보다 위로 간다 | `src/msa/l2/regime.py:92-98` | 8칸 전부를 요구하거나, 빠진 칸을 다이제스트에 세어 적는다(계수값은 그대로) | §2 · §1 | — |
| F16 | `msa scan` 지표 캐시 키가 실물 참조 상태 문자열(`physical_status`)만 봐서 FRED·수기 CSV 를 새로 받아도 `--force` 전까지 옛 축 1 판정을 쓴다 | `src/msa/l1/scan.py:218` | 캐시 키에 참조 파일의 내용 지문(또는 최종 관측일)을 넣는다 | §2 | — |
| F17 | `l1.blocks._to_panel` 이 실물 참조값을 발표 시차 없이 참조 월에 놓고, FRED 수정치를 그대로 쓴다. 백테스트 F 블록에 look-ahead 가 생길 수 있다(코드 확인, 영향 SUSPECTED) | `src/msa/l1/blocks.py:170-176` | 시리즈별 발표 시차를 선언하고 그만큼 미룬다. 빈티지가 없으면 그 사실을 백테스트 리포트에 적는다 | PIT · §1 | — |
| F18 | `msa backtest l1` 의 DSR 이 시도 수 608 로 계산된다. `docs/17` §6 은 668 로 정산하라고 적는다(하한). 시도 수가 적으면 DSR 이 낙관적이 된다. S2 채택 뒤에도 점수를 "복합" 이라 부른다는 지적은 이 문서에서 미확인 | `src/msa/l1/backtest.py:121-136` · `docs/17` §6 | `count_trials` 가 `docs/12`·`docs/17` 의 추가 시도를 더하도록 하고, 리포트가 출처별 시도 수를 나열한다 | §7 · §1 | — |
| F22 | `require_backtest_store` 가 `if meta and …` 라서 `store_meta` 가 비어 있으면 생존편향 검사를 건너뛰고 백테스트를 허용한다 | `src/msa/data/store.py:145` | 메타가 없거나 비면 거부한다(백테스트 경로 PIT 규약) | PIT · §2 | — |
| A-M10 · F7 | `price_beta_hist` 가 참조 시계열 저점이 0 이하이면 `math.log` 에서 터진다(수기 CSV 가 들어오면 발현, SUSPECTED). 월말 리샘플이 월간 FRED 값을 최대 한 달 일찍 쓸 수 있다는 지적도 있다(SUSPECTED) | `src/msa/l4/features.py:536-545` | 저점 ≤ 0 이면 사유와 함께 빈 결과. 리샘플 시점은 발표일 기준으로 맞춘다 | PIT · §2 | — |
| A-M3 | Sharadar 스토어에서 ETF 티커 DSL 이 빈 시계열 → `manual` 로 조용히 바뀐다(SUSPECTED — 스토어의 `prices` 에 ETF 가 있는지에 달림) | `src/msa/ops/check.py:88-134` | `StorePriceSource.closes` 가 ETF 에 `store.close_series` 폴백을 쓴다 | §2 | — |
| F3 | `picks._nd_cell` 이 `nd_basis` 의 옛 값 `mcap` 만 알아서 `mcap_nonpos`·`mcap_missing` 을 `x(?)` 로 찍는다. 같은 파일의 `_ND_BASIS_TEXT` 는 새 값을 안다. 표 열(`:540`)에서 확인했고, 다이제스트·텔레그램 영향은 followups 기재(미확인) | `src/msa/l4/picks.py:510` | `_ND_BASIS_TEXT` 를 한 출처로 써서 셀을 만든다. 새 basis 가 생기면 실패하는 테스트를 둔다 | §2 | — |
| F4 · F5 | 하드 필터 표시가 실제 적용과 다르다. E3 는 아무도 제외하지 않는데(`out["E3"] = False`) 사유 라벨·`declared_constants` 는 살아 있는 임계로 보이고, 미적용 수는 NaN·금융업만 센다. 반대로 백테스트 리포트는 E2 를 "미적용" 으로 찍지만 E2 는 비금융을 자른다 | `src/msa/l4/axes.py:202`, `:330`, `:600` · `src/msa/l4/backtest.py:1670-1681` | 표시를 코드가 실제로 적용하는 집합에서 만든다. E3 는 "적용 안 함(선언 필터 미계산)" 으로, E2 는 "금융업 미적용 · 비금융 n건 제외" 로 | §2 · §7 | — |
| F6 | `l4.risk.review` 가 테마 신뢰도를 그 테마 첫 행의 `j` 에서 가져온다. `j` 가 종목별 값이면 행 순서가 슬롯 예산을 바꾼다(`j` 가 종목별이라는 점은 followups 기재) | `src/msa/l4/risk.py:175-179` | 테마 단위 신뢰도 필드를 따로 싣고 그것을 읽는다. 행마다 다르면 경고한다 | §2 | — |
| F24 | L5 사례 낙폭 1.0(−100%)이 `further_loss_from` 에서 0 으로 잘려 `L_i` 의 그 항이 사라지는데, 가장 깊은 사례 선택은 그 사례를 고르고 사유 문구는 반대로 읽힌다. `_parse_case` 는 빈 문자열 출처도 출처로 센다 | `src/msa/l5/risk.py:526` · `src/msa/l5/inputs.py:465-478` | 낙폭 1.0 은 "남은 하락 = 1 − 0/(1−e)" 로 계산(또는 명시적 처리)하고, 빈 출처는 거부한다 | §2 · §3 | — |
| F25 | 증거 실사의 숫자 대조가 `400만` 에서 후보 `4` 를 뽑아 본문의 아무 `4` 와 맞춘다(거짓 확인). 1900~2099 사이 측정값은 연도로 보고 세지 않고 버린다 | `src/msa/l3/evidence_audit.py:62`, `:153` | 단위가 붙은 수는 단위를 편 값만 후보로 둔다. 연도로 버린 수를 세어 결과에 싣는다 | §3 · §2 | — |
| F26 | 증거 날짜 `%Y-%m`·`%Y` 가 그 기간 첫날로 읽혀 같은 달·해의 미래 증거가 `R_EVIDENCE_FUTURE` 를 통과한다(자리표시자 경고 `W_EVIDENCE_DATE_PLACEHOLDER` 는 뜨지만 거부는 아니다). 판정일이 프롬프트에 없다는 지적은 미확인 | `src/msa/l3/schema.py:155`, `:324-349` | 부분 날짜는 그 기간의 **마지막 날**로 미래 검사를 한다. 프롬프트에 판정일을 넣는다 | §3 · PIT | — |

## 4. P2 — 견고성·성능·문서 불일치 (30)

### 4.1 견고성·보안

| id | 문제 | 위치 | 고칠 방향 | 규칙 | 이슈 |
|---|---|---|---|---|---|
| A-L2 | 커밋 신원 검사가 범위를 못 풀면 0건 검사로 통과한다(fail-open) | `.github/workflows/commit-identity.yml:88` | `2>/dev/null \|\| true` 를 빼고 `rev-list --max-count=50` 로 범위를 만든다. 범위가 틀리면 실패 | — | — |
| A-L3 | 저널 가드 훅이 파싱 실패 시 통과하고 Bash(`sed -i`·`rm`)·NotebookEdit 경로를 막지 않는다 | `.claude/hooks/journal-guard.sh:5` | 파싱 실패는 `exit 2`. Bash 명령에 `journal/` 이 있으면 막는 매처를 더한다 | §6 | — |
| A-L4 | `load_entries` 가 front matter 를 못 읽는 저널을 세지 않고 건너뛴다 | `src/msa/ops/journal.py:750` | 건너뛴 파일 이름을 모아 경고와 개수로 돌려준다 | §2 | — |
| A-L5 | `write_record` 의 TOCTOU, 그리고 md 쓰기 실패 시 남은 스냅샷이 재시도를 `JournalImmutable` 로 막는다 | `src/msa/ops/journal.py:690-712` | 두 파일을 `x` 모드로 열고 실패 시 스냅샷을 되돌린다 | §6 | — |
| A-L6 | 재실행이 기각이 아니어도 `rejections-pending.yaml` 의 그 테마 옛 행이 남는다(소비자 없음 — 사람이 읽는 파일만 틀린다) | `src/msa/l3/pipeline.py:680-696` | 거르기·다시 쓰기를 `if` 밖으로 옮기고, 비면 파일을 지운다 | §2 | — |
| A-L7 | `rejections.yaml`·`watchlist.yaml` 읽고-고쳐-쓰기에 잠금이 없다(cron 과 수동 실행이 겹치면 마지막 쓴 쪽이 이긴다) | `src/msa/ops/ingest.py:589`, `:600` · `src/msa/cli.py:1655-1674` | `io.dir_lock` 으로 감싼다(`l3/pipeline.py` 가 이미 쓴다) | §2 · §6 | — |
| A-L8 | FRED 클라이언트에 재시도가 없고 전송 오류가 `FredError` 로 감싸지지 않아 `measure_all` 이 첫 일시 오류에 죽는다 | `src/msa/data/fred.py:231-237` | `httpx.HTTPError` → `FredError`, 429·5xx 에 짧은 유한 재시도. 메시지에 URL 을 넣지 않는다(키가 쿼리에 있다) | — | — |
| A-L9 | `EdgarClient` 에 429·403·5xx 백오프가 없고 HTML 오류 페이지의 `r.json()` 이 그대로 터진다(아직 CLI 에 연결 전) | `src/msa/data/edgar.py:630-640` | `Retry-After` 를 따르는 재시도, `EdgarError` 로 감싸기 | — | — |
| A-L10 | 통화가 섞인 발행사는 `non_usd` 표시가 사라진다(`by_concept` 가 비었을 때만 복사) | `src/msa/data/edgar.py:403-405` | 항상 `report.non_usd = facts.other_currency` | §2 | — |
| A-L11 | 같은 날 같은 주식 수의 두 클래스가 set 으로 합쳐져 `sharesbas` 가 적게 잡힌다(SUSPECTED) | `src/msa/data/edgar.py:529-532` | 사실의 식별자(`frame`·세그먼트)로 중복을 제거한다 | §2 | — |
| A-L12 | 종가 0 이면 `universe_rs` 가 `inf` 를 남겨 RS 최상위로 간다(SUSPECTED) | `src/msa/l4/features.py:754-755` | 0 이하 종가를 NaN 으로, `inf` 를 버리고 센다 | §2 | — |
| A-L13 · B-P3 | 증거 URL 실사가 본문 전체를 받은 뒤 `MAX_BYTES` 를 자르고, 전체 마감 시간이 없으며, 내부 주소(`127.0.0.1`·`169.254.169.254`)도 연다. URL 은 LLM 출력에서 온다 | `src/msa/l3/evidence_audit.py:514-516` | `stream` + 바이트 상한 + 전체 마감, 비공개 IP·비 http(s) 거부 | — | — |
| A-L14 | L4 백테스트 `jobs<=1` 이 워커 초기화를 부모에서 돌려 `MSA_STATE` 를 바꾸고 `Store` 를 닫지 않는다 | `src/msa/l4/backtest.py:400-406`, `:488` | 직렬 경로는 지역 변수로 만들고 `finally` 에서 닫는다. `os.environ` 을 건드리지 않는다 | — | — |
| F11b | `state/rejections.yaml` 이 추적도 무시도 되지 않는다. `docs/09` 는 `state/rejections-summary.md` 가 `.gitignore` 에 있다고 적지만 없다. `state/macro/` 무시 항목은 쓰는 코드가 없다(ARCH §8.11) | `.gitignore` · `docs/09-operations.md:257` | 대장을 커밋할지(사람 기록인가) 정해 `.gitignore` 에 명시하고, 요약은 무시, `state/macro/` 줄은 지운다 | §6 | — |
| F20 | `thesis.thesis_diff` 가 현재 문서의 축만 돌아서 없어진 축을 놓친다 | `src/msa/thesis.py:395-397` | `pa.keys() \| ca.keys()` 를 돈다 | §2 | — |
| F21 | `read_thesis_yaml`·`journal new` 가 중복 YAML 키를 조용히 받아 뒤 값이 이긴다. `io.load_yaml_mapping` 은 `ConstructorError` 만 잡아 문법 오류(`yaml.YAMLError`)가 계층 예외 없이 샌다 | `src/msa/thesis.py:92` · `src/msa/io.py:63` | 두 곳 모두 `_NoDuplicateKeyLoader` 를 쓰고 `yaml.YAMLError` 를 `err` 로 감싼다 | §2 | — |
| F23 | `themes.MEMBER_CATEGORIES` 는 캐나다 보통주를 넣지만 유니버스 커버리지 감사는 기본으로 뺀다. 두 모집단이 다르다 | `src/msa/themes.py:63` · `src/msa/data/universe.py:48-53` | 한쪽으로 맞추고 `docs/01` §6-3 과 대조한다. 바꾸면 커버리지 감사를 다시 돌린다 | §2 | — |
| F27 | 축 2·4 에 금지된 `death` 판정이 스키마를 통과하고 무시된다. enum 밖 판정은 종료코드 2 가 아니라 트레이스백으로 죽는다(정확한 줄은 미확인) | `src/msa/l3/schema.py` · `src/msa/l3/contracts.py:93` | 축별 허용 판정을 스키마에서 거부(종료코드 2) | §3 · §5 | — |
| F28 | L3 오래된 데이터 경고(`stale_note`)가 리포트·thesis 까지 가지 않는다는 지적(미확인). 월간 실행이 `plan.md` 를 쓴 뒤 `ProposalError` 로 멈출 수 있다 | `src/msa/l3/pipeline.py:723-768` · `src/msa/l5/run.py:595` · `src/msa/l5/positions.py:290` | 경고를 thesis `warnings` 에 싣는다. 제안 검사를 계획서 쓰기 전에 한다 | §2 | — |

### 4.2 성능 (모두 시간 측정 없음 — 코드 읽기로 낸 호출 횟수다)

| id | 문제 | 위치 | 고칠 방향 | 규칙 | 이슈 |
|---|---|---|---|---|---|
| B-P1 | `store_end()` 가 `build_features` 마다 `max(date)` 를 다시 질의한다(L4 백테스트에서 테마×월 횟수) | `src/msa/l4/features.py:810` · `src/msa/data/store.py:300` | 읽기 전용 연결이므로 `Store` 에 메모한다 | — | — |
| B-P2 | SPY 거래일 달력을 `build_features` 마다 다시 읽는다 | `src/msa/l4/features.py:727-734` | `Store` 단위로 한 번 읽고 자른다 | — | — |
| B-P4 | EDGAR 변환의 사실 조회가 개념 목록 전체를 매번 훑는다(아직 연결 전, 대량 적재 전에 필요) | `src/msa/data/edgar.py:315-345` | `(concept, end)` 색인. PIT 필터 `filed <= asof` 는 그대로 | PIT | — |

### 4.3 문서–코드 불일치 (`ARCHITECTURE.md` §8)

| id | 문제 | 위치 | 고칠 방향 | 규칙 | 이슈 |
|---|---|---|---|---|---|
| C8.2 · C8.3 | `docs/00` §3·`pipeline/daily.py` 머리말은 일일 실행이 LLM 을 부르지 않는다고, `msa.l4` 머리말은 "LLM 없음" 이라고 적는다. 실제로는 `research`·`audit` 단계와 `l4/analyst.py` 가 LLM 을 쓴다 | `docs/00-overview.md` §3 · `src/msa/pipeline/daily.py` 머리말 · `src/msa/l4/__init__.py` | 문서를 코드에 맞춘다(§4: 종목은 여전히 결정론 계층이 고른다는 점을 함께 적는다) | §4 | — |
| C8.4 | `msa.ops`·`msa.pipeline` 머리말의 import 경계 서술이 실제(`ops/check.py` → `l5.ladders`, `l5/optimize.py` → `l3.gates`)와 다르다 | 각 패키지 `__init__.py` | 경계를 지킬지(상수를 공용 모듈로) 서술을 고칠지 정하고, 정하면 import 검사 테스트를 둔다 | — | — |
| C8.5 | `docs/08` §1 의 yfinance 폴백과 §5 의 vendoring 목록이 코드에 없다 | `docs/08-data-contract.md` | 문서에서 지우거나 "계획" 으로 표시 | — | — |
| C8.6 | `docs/18` §6·§7 과 `cli.py` 안내가 해지된 Sharadar 일간 적재를 안내한다 | `docs/18-daily-run.md` · `src/msa/cli.py` `_echo_store_lag`·`_echo_required_tickers` | 스토어가 멈춰 있다는 사실과 대안(`docs/28`)을 안내 | — | — |
| C8.7 | `docs/28` §3 은 `msa doctor` 가 `MSA_SEC_USER_AGENT` 를 점검한다고 적지만 점검이 없다 | `src/msa/doctor.py` | 설정 일원화 PR 뒤 doctor 점검을 설정 정의에서 만든다 | — | — |
| C8.8 | `CLAUDE.md` PIT 절은 `data/pit.py` 가 지표·경로별 PIT 여부를 선언한다고 적지만 그 선언이 없다(L1·L4 는 양쪽 경로 모두 엄격 PIT) | `src/msa/data/pit.py` · `CLAUDE.md` PIT 절 | 선언 표를 `pit.py` 에 두거나 규약 서술을 고친다 — 규약 문서 변경은 사람이 정한다 | PIT | — |
| C8.9 | `ops/scheduler.py` 월간 Job 설명이 "L0 적재" 로 시작하고 `--provider anthropic` 을 권한다(기본은 `claude_code`) | `src/msa/ops/scheduler.py:62-64` | 설명을 `run_monthly` 와 `CLAUDE.md` 운영 흐름에 맞춘다 | — | — |
| C8.10 | `docs/cli-reference.md` 에 빠진 명령·옵션(`msa version`, `ops why`, `ops audit-evidence`, `journal template`, `run daily --no-audit/--no-readme/--no-research` 등)과 `run monthly --provider` 목록의 `claude_code` 누락 | `docs/cli-reference.md` | 채우고, typer 앱에서 명령 목록을 뽑아 문서와 대조하는 테스트를 둔다 | — | — |

## 5. P3 — 정리 (14)

| id | 문제 | 위치 | 고칠 방향 | 규칙 | 이슈 |
|---|---|---|---|---|---|
| F2 | `scripts/` 가 CI·`make check` 의 ruff 범위 밖이고, followups 기준 `ruff check scripts` 가 23건(E501, `make_hero.py:30` 의 쓸모없는 `noqa: E402`)을 낸다(건수는 이 문서에서 다시 세지 않았다) | `Makefile:17-25` · `.github/workflows/ci.yml:36-40` · `scripts/` | 고친 뒤 범위에 `scripts` 를 넣는다 | — | — |
| B-P5 | `run_picks` 가 테마마다 `Store`·`themes.yaml`·`tickers`·멤버십을 다시 연다 | `src/msa/l4/picks.py:263-270` | 선택 인자로 받아 루프 밖에서 한 번 연다 | — | — |
| B-P6 | 커버리지 관문이 지문 캐시 밖에서 `latest_mcap()` 전체 집계를 매 스캔 돈다 | `src/msa/l1/scan.py:114` | 결과를 스토어 지문으로 캐시 | §2 | — |
| B-P7 | L4 백테스트가 1M 호라이즌의 IC·필터 프레임을 계산하고 버린다 | `src/msa/l4/backtest.py:1181-1185` | 버릴 호라이즌은 계산하지 않는다(시도 수 정산과 대조) | §7 | — |
| B-P8 | 백테스트가 테마-월마다 11년치 `fundamentals` 를 다시 읽는다 | `src/msa/l4/features.py:810-899` | 테마당 한 번 읽고 `datekey <= asof` 로 자른다(PIT 유지) | PIT | — |
| B-P9 | `code_fingerprint` 가 호출마다 소스를 다시 읽고 해시한다 | `src/msa/io.py:189-210` | `functools.lru_cache` | — | — |
| B-P10 | 같은 thesis YAML 을 테마마다 두 번 파싱한다 | `src/msa/pipeline/daily.py:1168`, `:1175` | 한 번 읽어 넘긴다 | — | — |
| B-D1 | `vendor/taa_signals.py` 의 `to_monthly`·`sma_ratio` 를 아무도 쓰지 않는다 | `src/msa/vendor/taa_signals.py:20`, `:37` | 지운다 | — | #45 에서 지움 |
| B-D2 | `vendor/telegram.py` 의 `Notifier`·`send_sync`·`ConsoleNotifier` 를 아무도 쓰지 않는다 | `src/msa/vendor/telegram.py:52`, `:127`, `:132` | 지운다 | — | #45 에서 지움 |
| B-D3 | `l35/analyst.schema_json()` 을 아무도 쓰지 않는다 | `src/msa/l35/analyst.py:238` | 지우거나 디버그 명령에 연결 | — | #45 에서 지움 |
| B-D4 | `msa.pipeline` 이 아무도 쓰지 않는 7개 이름을 재수출하고, 그 즉시 import 가 `assemble` 에 cvxpy 를 끌고 온다 | `src/msa/pipeline/__init__.py:13-31` | 재수출을 지운다 | — | #45 에서 지움 |
| B-T1 | 테스트에서만 쓰는 심볼 20개(그중 `SearchBudget.charge`·`SearchTool.search`·`CostLedger.total` 은 `docs/16` #24 의 "죽은 표면") | `AUDIT_MASTER.md` 부록 B 표 | 오라클·문서 상수는 남기고, `docs/16` #24 세 개는 연결하거나 지운다 — 하나씩 결정 | — | — |
| C8.11 | 사소한 문서: `run_quarterly` 독스트링 "세 명령"(실제 둘), `msa.l3` 머리말의 "거시 상태", `state/audits/` 경로를 `Paths` 가 아니라 `cli.py` 가 만든다 | `src/msa/pipeline/run.py` · `src/msa/l3/__init__.py` · `src/msa/cli.py` | 고친다. `state/audits/` 는 `Paths` 로 옮긴다 | — | — |
| C8.1b | 일일 README 블록은 이제 `docs/guide.md` 만 갱신한다. `docs/guide.en.md` 에도 같은 마커가 있는데 갱신 대상이 아니다(의도인지 미확인) | `src/msa/pipeline/daily.py` `LATEST_BLOCK_PATH` · `docs/guide.en.md` | 영문 블록을 갱신할지, 마커를 지우고 한국어 판을 가리킬지 정한다 | §7 | — |

## 6. 아키텍처 방향

감사가 찾은 결함은 대부분 몇 가지 모양으로 모인다. 행을 하나씩 고치는 것과 별개로, 같은 모양이 다시 생기지 않게
코드가 가야 할 방향을 적는다.

**상태 쓰기는 한 경로로.** 사람 대장(`rejections.yaml`·`watchlist.yaml`·`positions.yaml`·증거 처리 대장)과
캐시가 제각각 `write_text`·`to_csv` 로 쓰인다(A-M5·A-M6·F11a). 원자적 쓰기는 `l4/features.py`·`data/store.py`
에 이미 있으므로, `msa.io` 에 tmp + `os.replace` 헬퍼 하나를 두고 모든 쓰기를 그리로 보낸다. 읽고-고쳐-쓰는
대장은 같은 자리에서 `io.dir_lock` 을 잡는다(A-L7). 그다음 `write_text` 를 `src/msa` 에서 직접 부르는 곳을
찾아 실패하는 테스트(또는 ruff 규칙)를 두면 같은 종류가 다시 들어오지 않는다. 저널은 `x` 모드로 열어
append-only(§6)를 파일 시스템 수준에서도 지킨다(A-L5).

**파이프라인 단계는 모두 가드한다.** `run_daily` 앞쪽 단계는 이미 `StepResult` 로 실패를 보고하는데, 트리아지
뒤 블록만 맨몸이다(F10). 규칙은 "한 블록의 실패는 그 블록의 `failed` 행이 되고, 단계 표(`daily-run.json`)는
`finally` 에서 반드시 쓴다" 이다. 알림도 같다: 알림 하나의 문구 위반이 점검 전체를 멈추지 않고(F8), 전송
실패는 폴링 성공으로 기록되지 않는다(A-M11). 단계 목록과 가드를 표로 선언해 두면 새 블록이 빠지지 않는다.

**"가장 최근" 은 항상 `asof` 를 받는다.** 레짐(`l2.regime.latest`), 수급 조사, 보유 점검 가격, 지표 캐시가 각자
"가장 최근 파일" 이나 "마지막 종가" 를 읽는다(A-M7·F14·F16, H2 는 #32 에서 고침). 최신 산출물을 읽는 함수는
`asof` 를 받아 그 이전 것만 고르고, 고른 것의 날짜를 결과에 싣는다. 합성 산출물(`--dry-run`)은 실제 경로에
쓰지 않는다. 이것은 PIT 규약(`CLAUDE.md` PIT 절)의 운영 경로 판이다.

**오류는 계약대로 나간다.** 종료코드 2(스키마 거부)·3(제공자 오류)은 운영 규칙이 기대는 계약인데, SDK 예외와
OS 오류가 그 밖으로 샌다(A-M8·A-M9·F27·A-L8·A-L9). 외부 경계(LLM 제공자, FRED, EDGAR, 텔레그램, 증거 URL)마다
예외를 계층 예외로 감싸는 지점을 하나씩 두고, 메시지에는 URL·키를 넣지 않는다(H1 과 같은 이유).

**표시는 실제 적용에서 만든다.** E2·E3 라벨, `nd_basis` 셀, DSR 시도 수(F3·F4·F5·F18)는 모두 코드가 하는 일과
리포트가 말하는 일이 따로 관리되다 어긋난 것이다. `msa.basis` 의 "같은 값은 한 출처" 테스트처럼, 리포트 문구를
코드의 적용 집합·상수에서 생성하고 둘이 어긋나면 실패하는 테스트를 둔다. 가중치·임계값은 건드리지 않는다(§1).

**설정은 한 객체로.** 환경 변수(`MSA_STATE`·`MSA_DUCKDB`·`MSA_TELEGRAM_*`·`MSA_SEC_USER_AGENT` 등)를 모듈마다
읽는 구조는 진행 중인 #44(`msa.settings`)가 한곳으로 모은다. 그 뒤로는 `msa doctor` 점검(C8.7)과
백테스트 워커의 환경 변경(A-L14)을 설정 객체를 넘기는 방식으로 바꾼다.

**CI 는 사용자가 실제로 돌리는 것을 덮는다.** `scripts/` 는 `make demo` 와 Windows quickstart 잡이 돌리는데
린트 범위 밖이다(F2). macOS 설치는 한 번 깨진 뒤 잡이 빠졌다(F1). 가드 두 개(커밋 신원, 저널 가드)는 실패할 때
통과한다(A-L2·A-L3). 순서: `scripts/` 린트 정리 → 범위 편입, macOS 원인 확인 → 잠금 조정 → 잡 복귀, 가드는
fail-closed 로.

## 7. 완료된 것

| id | 무엇 | PR |
|---|---|---|
| H1 | httpx INFO 로그에 FRED 키·텔레그램 토큰이 남던 것 | #32 |
| H2 | 보유 점검이 멈춘 스토어의 종가로 판정하면서 날짜를 숨기던 것 | #32 |
| H3 | 일일 README 블록 대상이 `README.md` 라 매일 `skipped` 되던 것 → `docs/guide.md` (ARCH §8.1) | #32 |
| H4 | 공개 저장소 `.gitignore` 에 `.env.*`·`credentials.json`·`state/positions.yaml` 이 없던 것 (ARCH §8.11 의 보유 내역 부분) | #32 |
| — | 핵심 소스 75개의 파일별 정밀 리뷰·데이터 흐름 명세 (`docs/code_reviews/`) | #33 |

같은 라운드에서 진행 중이라 이 문서가 계획하지 않는 것: 설정
일원화와 TypedDict 입출력 스키마(#44), 독스트링·타입 힌트 보강·데드 코드 정리(#45).
