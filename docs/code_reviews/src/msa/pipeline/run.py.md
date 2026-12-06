# src/msa/pipeline/run.py

케이던스 실행기다. 월간(`scan → select → research → ingest → picks → assemble → portfolio → report`), 주간(`scan → check → report`), 분기(명령 목록만 출력)를 한 장부(`RunReport`/`StepResult`)로 묶고, 단계별 실패를 격리해 표와 종료코드로 돌려준다.
파이프라인에서는 L1·L3·운영 적재·L4·배선 W1·L5 를 한 번에 잇는 오케스트레이터이고, 일간(`pipeline/daily.py`)도 이 모듈의 장부·`run_cadence_check`·`_roots` 를 쓴다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `RunError` | 인자·상태 오류 | — | — | `cli.py`, `pipeline/daily.py` |
| `MONTHLY_STEPS`, `WEEKLY_STEPS`, `PROVIDERS`(`none, claude_code, mock, fixture, anthropic`), `ASSEMBLE_EMPTY_MARKER` | 상수 | — | — | 내부, `daily.py`, tests |
| `StepResult` | `(name, status, detail, artifacts)` | — | — | `daily.py` |
| `RunReport` | `(cadence, asof, started_at, steps, notes, write)` + `exit_code`, `table_md()` | — | — | `daily.py`, `cli.py` |
| `run_json_name(cadence)` | `<cadence>-run.json` | `str` | — | `daily.py`, tests |
| `write_run_files(report, out_dir)` | `*-report.md`·`*-run.json` | `list[Path]` | `OSError` | `daily.py`, 내부 |
| `run_cadence_check(*, asof, mode, write, send, paths=None)` | 보유 점검 + 알림 + 폴링 기록 | `CheckOutcome` 류 | `RunError`(positions 없음), 점검 예외 | `run_weekly`, `daily.py` |
| `run_monthly(*, asof=None, top_k, provider="none", themes=(), write=True, …)` | 월간 실행 | `RunReport` | `RunError`(인자·제공자) | `cli.py`(`run monthly`) |
| `run_weekly(*, asof=None, write=True, send=False, …)` / `run_weekly_check` | 주간 실행 | `RunReport` | `RunError` | `cli.py`(`run weekly`) |
| `quarterly_commands()` | 분기 명령 목록 | `list[str]` | — | `cli.py`(`run quarterly`) |

## 데이터 흐름

입력
- DuckDB(`MSA_DUCKDB`, 읽기 전용) — 스캔·picks·점검의 `Store(p.duckdb)`.
- `state/` 전반: `scans/`, `theses/`, `picks/`, `positions.yaml`, `watchlist.yaml`, `rejections.yaml`, 사람 논지 디렉터리.
- 제공자: `--provider` 가 `claude_code` 면 로컬 `claude` 하위 프로세스, `anthropic` 이면 API 키.
- env: 텔레그램 두 변수(`deliver(use_env=send)`).
- 시계: `_asof_str` 은 로컬 `date.today()`, `started_at` 은 로컬 `datetime.now()`.

변환과 쓰기
1. `_roots(write)` — `write=False` 면 임시 디렉터리 샌드박스를 루트로 삼고, 진짜 `state/theses/` 는 `theses_fallback_root` 로만 읽는다. 저장소 상태를 오염시키지 않는다.
2. 월간 scan → `state/scans/<asof>/`. select → 상위 K + `--themes`.
3. research → `state/theses/<asof>/`(제공자 `none` 이면 skipped).
4. ingest → `_located_jobs` 가 회차 날짜로 `ops.ingest` 를 부른다. 저장소 `journal/`, `state/watchlist.yaml`, `state/rejections.yaml` 에 쓴다. 여러 회차 디렉터리가 있으면 `_round_jobs` 는 첫 회차만 적재한다.
5. picks → `state/picks/<asof>/<theme>/`. assemble → `state/portfolio_inputs/<asof>/`. 0건(`ASSEMBLE_EMPTY_MARKER`)이면 `skipped`, 계약 위반이면 `failed` + exit 1.
6. portfolio → L5 제안(`positions-proposal.yaml` 등).
7. report → `state/runs/<asof>/<cadence>-report.md`·`<cadence>-run.json`.
8. 주간: scan → `run_cadence_check(mode="weekly")` → `state/checks/<asof>/…`, `alerts.json`. `send=True` 이고 `out_dir` 이 있을 때만 `deliver`. 끝에 `tracker.mark_polled()`.

원자성·멱등성: 모든 쓰기가 비원자적 `write_text`/`to_csv` 다. 같은 `asof` 로 다시 돌리면 대부분 덮어쓴다. ingest 는 기각 대장 키 `(theme, asof)` 로 중복을 건너뛴다(`ops/ingest.py` 리뷰의 크래시 창 참고). research 는 제공자를 다시 부른다.

## 불변식·규칙

- §2: 단계마다 `try` 로 격리하고 실패 사유를 표에 남긴다. assemble 의 "정상 0건" 과 "계약 위반" 을 구별한다.
- §4: research 는 테마 논지만 만들고 종목은 picks(L4)가 고른다.
- §6: 월간 `write=True` 는 ingest 를 거쳐 저장소 `journal/` 에 새 파일만 추가한다. 기존 파일은 `JournalImmutable` 로 막힌다.
- §8: portfolio 는 제안 파일만 쓰고 주문하지 않는다.
- 텔레그램: 주간 기본값이 `send=False` 다(2026-08-26 수정). `write=False` 면 `out_dir` 이 없어 `deliver` 를 부르지 않는다.
- 케이던스별 `run_json_name` 으로 같은 날의 월간·주간 단계 표가 서로를 덮지 않는다.

## 심층 리뷰

1. **위험 · VERIFIED** — `_write_report` 안의 두 번째 `write_run_files` 호출은 `try` 밖이다. 첫 쓰기에서 실패를 `report` 단계 `failed` 로 기록한 뒤 표를 다시 쓰는데, 디스크 오류처럼 같은 원인이면 두 번째 호출에서 예외가 그대로 올라가 `RunReport` 가 반환되지 않는다. 단계 격리 원칙이 마지막 단계에서 깨진다.
2. **위험 · SUSPECTED** — 같은 날 월간과 주간이 `state/scans/<asof>/` 에 함께 쓰고 잠금이 없다. 1영업일이 월요일이면 cron 07:00 월간과 07:30 주간이 겹친다(`ops/scheduler.py` 리뷰 2번). 단계 표 충돌은 `run_json_name` 으로 막았지만 스캔 스냅샷과 `latest_scan_dir` 이 가리키는 대상은 막지 못했다. 월간 research 가 읽는 스캔이 그 사이 주간 스캔으로 덮일 수 있다. `msa.io.dir_lock` 을 쓰지 않는다.
3. **개선 · VERIFIED** — `run_cadence_check` 의 `lookback_days` 는 계산만 하고 쓰지 않는다. 점검의 가격 창은 `check.py` 에서 따로 정해지므로, 이 값을 바꿔도 아무 일도 일어나지 않는다는 함정이 남는다.
4. **개선 · VERIFIED** — `_find_human_thesis` 가 `pipeline/assemble.py` 와 같은 본문으로 중복돼 있다. 탐색 순서가 갈라지면 월간의 "사람 논지 우선" 판정과 assemble 의 실제 입력이 서로 다른 파일을 가리킬 수 있다.
5. **위험 · VERIFIED** — `_round_jobs` 는 회차 디렉터리가 여러 개일 때 첫 회차만 적재한다. 나머지는 리포트 문구로만 남고 수를 세지 않는다. §2 의 "제외한 것은 세어서 돌려준다" 에 비추면 건너뛴 회차 수를 단계 detail 에 넣어야 한다.
6. **위험 · VERIFIED** — 월간 `write=True` 는 저장소 `journal/` 에 파일을 만들지만 커밋하지 않는다. 사람이 커밋하기 전까지 `msa journal verify`(HEAD 대조)는 그 파일을 보호하지 못한다. 실행 결과 notes 에 "커밋 필요" 안내가 없다.
7. **개선 · VERIFIED** — 시계가 로컬이다. `_asof_str` 은 `date.today()` 를 쓰고 `asof_or_today` 의 미 세션 클램프와 따로 논다. 자정 전후나 다른 시간대 호스트에서는 스캔 디렉터리 날짜와 단계 표 날짜가 하루 어긋날 수 있다.
8. **좋은 점 · VERIFIED** — `write=False` 실행이 샌드박스 루트를 쓰면서도 진짜 논지는 폴백으로만 읽는다. 드라이런이 저장소 상태를 바꾸지 않으면서 현실적인 입력을 본다.
9. **좋은 점 · VERIFIED** — `ingest` 가 오늘 날짜가 아니라 회차(round) 날짜로 적재해, 백필 실행에서도 저널 파일명과 기각 대장 `asof` 가 원래 판정일을 가리킨다. 주간 `send` 기본값을 `False` 로 바꾼 사고 이력이 테스트(`test_weekly_only_sends_when_asked`)로 고정돼 있다.

## 테스트

- `tests/test_pipeline_run.py` — 월간 단계 순서·격리·제공자 검증, no-write 샌드박스, assemble 0건 → skipped, 계약 위반 → failed, 주간 점검·발신 조건, `test_monthly_and_weekly_on_the_same_day_keep_both_step_tables`, `test_weekly_only_sends_when_asked`, 분기 명령 목록.
- 간접: `tests/test_pipeline_daily.py`(장부·`run_cadence_check` 공유), `tests/test_pipeline_assemble.py`, `tests/test_ops_ingest.py`.
- 빈 곳: (1) `_write_report` 의 두 번째 쓰기 실패. (2) 여러 회차 디렉터리에서 건너뛴 회차의 집계. (3) 월간·주간 동시 실행의 스캔 스냅샷 경합. (4) `lookback_days` 가 무시된다는 사실.
