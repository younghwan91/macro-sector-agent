# src/msa/doctor.py

`msa doctor` 의 구현이다. 산출물 디렉터리 쓰기 권한·DuckDB 스토어·L3 LLM(`claude` CLI 또는 Anthropic 키)·`FRED_API_KEY` 네 가지를 한 번에 점검하고, 빠진 것마다 다음 행동 한 줄과 **지금 돌릴 수 있는 명령** 목록을 낸다.
아무것도 쓰지 않고 네트워크를 부르지 않는 진단 모듈이다. 스토어 지연 임계 `STORE_LAG_WARN_DAYS` 의 정본이기도 하다(`msa data status` 가 같은 값을 쓴다).

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `STORE_LAG_WARN_DAYS` | `4` | 상수 | — | `cli.py`(`STORE_LAG_WARN_DAYS` 재노출), `tests/test_doctor.py` |
| `Status` | `Literal["ok","warn","missing","fail"]` | 타입 | — | 같은 파일 |
| `Check` | frozen dataclass(`key, label, status, detail, hint=None`) | — | — | 같은 파일 |
| `Report` | frozen dataclass(`checks`) + `exit_code`(fail 이 있으면 1)·`runnable()` | — | `_status` 는 키가 없으면 `StopIteration` | `cli.py` |
| `diagnose` | `(*, today=None, which=shutil.which) -> Report` | 네 점검 결과 | 정상 경로에서는 없음(스토어 오류는 `fail` 로 접는다) | `cli.py`(`doctor`), `tests/test_doctor.py` |
| `render` | `(rep: Report) -> str` | 사람이 읽는 표 | — | `cli.py`, `tests/test_doctor.py` |

## 데이터 흐름

- 입력: `paths()`(`MSA_STATE`·`MSA_DUCKDB`), 파일 시스템 권한(`os.access`), DuckDB 스토어(읽기 전용으로 열어 `prices` 최종일과 `store_meta`), `PATH` 의 `claude`(`shutil.which`), 환경변수 `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN`·`FRED_API_KEY`, 오늘 날짜(로컬 `date.today()`).
- 변환:
  - `_check_state`: 없는 경로면 존재하는 조상까지 올라가 쓰기 권한을 본다.
  - `_check_store`: 파일 없음 → `missing`; `Store` 열기 실패(`StoreError`·`duckdb.Error`·`OSError`) → `fail`; `prices` 비었음 → `fail`; `today − end` 달력 일수가 4 초과 → `warn`.
  - `_check_llm`: CLI 있음 → `ok`; 키만 있음 → `warn`; 둘 다 없음 → `missing`.
  - `Report.runnable`: 상태 조합으로 명령 목록을 만든다.
- 출력: `Report` 와 문자열. 종료 코드는 `fail` 이 하나라도 있을 때만 1 이다(없는 것은 오류가 아니다).

## 불변식·규칙

- 머리말: "없는 것을 오류로 다루지 않는다" — 스토어가 없는 처음 온 사람에게 종료 코드 1 을 주면 데모조차 못 돌리는 줄 안다.
- `CLAUDE.md` 운영 흐름: 스토어가 2026-09-10 에서 멈춰 있으므로 `warn` 의 detail 이 "리포트의 가격·낙폭은 이 날짜 기준이다" 를 적는다(오늘 기준인 척하지 않는다).
- `_NO_STORE_HINT`: "무료 데이터 적재는 아직 없다 — 있는 척하지 않는다."

## 심층 리뷰

- **위험 (VERIFIED)** — 스토어 지연을 **로컬 달력 날짜**로 잰다: `lag = (today - end).days`, `day = today or date.today()`. `src/msa/dates.py::last_possible_us_session` 이 바로 이 비교가 KST 에서 거짓 경고를 낸다는 이유로 만들어졌는데 여기서는 쓰지 않는다. 임계 4일이 대부분을 흡수하지만 상수 주석이 "거래일 기준 3일" 이라고 말하는 것과 실제 계산(달력일·로컬 날짜)이 다르다.
- **위험 (VERIFIED)** — `warn` 의 hint 가 "적재 방법: msa data status 출력 참조" 인데, 그 출력(`src/msa/cli.py::_echo_store_lag`)은 `opt-factor ingest --provider sharadar …` 를 안내한다. `CLAUDE.md` 에 따르면 Sharadar 구독은 2026-09-14 해지됐고 일간 적재 DAG 도 꺼졌다. 지금 스토어는 늘 `warn` 이고, 사람이 따라가는 안내는 더 이상 동작하지 않는 절차다. 상수 주석(`portfolio-research` 의 `opt-factor ingest` 가 적재한다)도 같은 이유로 낡았다.
- **위험 (VERIFIED)** — `_check_store` 가 `with Store(db) as s` 로 여는데, `Store.__init__` 안의 `_verify_schema` 가 `SchemaDrift` 를 던지면 `__exit__` 가 불리지 않아 DuckDB 연결이 닫히지 않는다(`src/msa/data/store.py` 쪽 결함). doctor 는 단발 실행이라 영향이 작지만, 같은 프로세스에서 다시 열면 잠금이 남을 수 있다.
- **개선 (VERIFIED)** — `_check_state` 는 조상 디렉터리의 `W_OK` 만 본다. `MSA_STATE` 가 디렉터리가 아니라 **파일**을 가리키면 쓰기 권한은 있어 `ok` 가 나오지만 첫 실행의 `mkdir` 이 실패한다.
- **개선 (VERIFIED)** — `runnable()` 이 `llm == "ok"` 이면 `msa research` 를 권하지만, `CLAUDE.md` 의 "`msa research` 는 한 번에 하나씩" 규칙이나 `msa run monthly` 의 기본 `--provider none` 은 언급하지 않는다. 진단 출력에 그 한 줄이 있으면 첫 사용자의 병렬 실행 사고(2026-08-29, 종료코드 3)를 줄인다.
- **좋은 점** — `which` 와 `today` 를 주입받아 결정론적으로 테스트된다. 상태 네 가지와 종료 코드 규약을 머리말 표로 고정했다. Windows 에서는 PowerShell 문법(`$env:NAME = "..."`)으로 안내한다(`_set_env_hint`).

## 테스트

- `tests/test_doctor.py`(13개) — 전부 갖춤, 스토어 없음(`missing`·데모 안내), 지연 경고와 경계값, 기대 테이블 없음(`SchemaDrift` → `fail`), DuckDB 가 아닌 파일(`fail`), CLI 없음·키만 있음, FRED 키 없음, 쓰기 불가 `state/`, CLI 종료 코드, 스토어 출처 표기, OS 별 안내 문법(`_WINDOWS` monkeypatch). `build_store` 로 합성 스토어를 만든다.
- 공백: `MSA_STATE` 가 파일을 가리키는 경우, KST/ET 경계에서의 지연 계산, `SchemaDrift` 뒤 연결이 닫히는지를 보는 테스트가 없다.
