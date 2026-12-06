# src/msa/config.py

경로와 키 설정이다. DuckDB 스토어·Sharadar 벌크·`state/` 산출물 루트를 환경변수(`MSA_DUCKDB`·`MSA_SHARADAR_RAW`·`MSA_STATE`)로 덮어쓸 수 있게 하고, `state/` 아래 하위 경로 이름을 `Paths` 속성으로 한 번만 적는다.
FRED 키(`FRED_API_KEY`) 조회와 리포트용 상대 경로(`rel`)도 여기 있다. 거의 모든 계층이 임포트하는 바닥 모듈이다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `REPO_ROOT` | `Path(__file__).resolve().parents[2]` | 상수 | — | `cli.py`, `thesis.py`, `ops/journal.py`, `ops/scheduler.py`, `pipeline/daily.py`, `pipeline/run.py`, 테스트 다수 |
| `JOURNAL_DIRNAME` | `"journal"` | 상수 | — | `ops/journal.py` |
| `Paths` | frozen dataclass(`duckdb`, `sharadar_raw`, `state`) + 속성 25개 | 경로 | — | 거의 전 계층 |
| `paths` | `() -> Paths` | 호출 시점 환경변수로 만든 `Paths` | — | `cli.py`, `doctor.py`, `themes.py`, `thesis.py`, `sector.py`, `data/store.py`, `l1/*`, `l3/contracts.py`, `l4/*`, `l5/run.py`, `ops/*`, `pipeline/*` |
| `rel` | `(path) -> str` | 저장소 루트 기준 POSIX 상대 경로, 밖이면 절대 POSIX 경로 | — | `thesis.py`, `ops/ingest.py`, `pipeline/assemble.py`, `pipeline/daily.py`, `pipeline/run.py` |
| `MissingApiKey` | `(MsaError, RuntimeError)` | — | — | `cli.py`, `data/fred.py`(간접) |
| `fred_api_key` | `() -> str` | 공백 제거한 키 | `MissingApiKey` | `cli.py`(`data status`), `data/fred.py`(`FredClient.__init__`) |
| `_env_path` (비공개) | `(name, default) -> Path` | 비었거나 공백이면 기본값, 아니면 `expanduser` | — | `paths` |

`Paths` 의 주요 속성: `cache`·`scans`·`theses`·`picks`·`portfolio`·`portfolio_inputs`·`checks`·`runs`·`balance`·`stock_notes`·`regime`·`evidence_resolutions`·`daily`·`backtests_l1`·`backtests_l4`·`backtests_l4_structures`·`calibration`·`physical`·`fred_cache`·`manual_dir`·`cases_dir`·`cases`·`case_studies`(저장소 `docs/cases`)·`themes_yaml`·`positions`·`watchlist`·`rejections`·`rejections_summary`·`journal`(저장소 `journal/`).

## 데이터 흐름

- 입력: 환경변수 `MSA_DUCKDB`(기본 `~/data/us_micro.duckdb`), `MSA_SHARADAR_RAW`(기본 `~/data/sharadar`), `MSA_STATE`(기본 `<repo>/state`), `FRED_API_KEY`.
- 변환: `paths()` 가 **호출할 때마다** 환경변수를 읽는다(임포트 시점 고정이 아니다 — 테스트의 `monkeypatch.setenv` 와 `msa demo` 의 환경 전환이 여기에 기댄다).
- 출력: `Paths` 객체와 문자열. 파일을 만들거나 쓰지 않는다.
- 예외적 경로: `case_studies` 와 `journal` 은 `MSA_STATE` 를 따르지 않고 `REPO_ROOT` 아래다(커밋되는 기록이기 때문).

## 불변식·규칙

- `CLAUDE.md` §2: `MissingApiKey` 독스트링 — 키가 없으면 조용히 건너뛰지 않고 던진다.
- `CLAUDE.md` §6: `journal` 속성이 저장소 루트의 `journal/` 을 가리킨다(append-only 대상의 위치 정본).
- "디렉터리 이름은 한 곳에만 적는다" — 계층이 `p.state / "scans"` 를 각자 만들면 이름이 조용히 갈라진다는 머리말의 규약.
- `rel`: 산출물에 절대 경로를 남기지 않는다, 구분자는 항상 `/`(#19).

## 심층 리뷰

- **위험 (VERIFIED)** — `rel()` 은 입력 경로를 `resolve()` 하지 않는다. `REPO_ROOT` 는 `resolve()` 된 실경로이므로, 심볼릭 링크를 거친 경로(예: `MSA_STATE` 를 링크 경로로 지정하거나 저장소를 링크된 디렉터리에서 연 경우)는 `relative_to` 가 실패해 **절대 경로가 그대로 산출물에 남는다.** 이 함수가 막으려던 바로 그 결과다. `Path(path).resolve()` 후 비교하거나, 실패 시 경고를 남기는 편이 낫다.
- **위험 (VERIFIED)** — 산출물에 절대 경로를 남기지 않는다는 규약을 모든 호출자가 지키지는 않는다. `src/msa/cli.py::ops_audit_evidence` 는 `"thesis": str(path)` 로 절대 경로를 감사 JSON 에 쓰고, `src/msa/thesis.py::thesis_head` 의 읽기 실패 분기는 `source=str(f)` 를 쓴다. `rel` 을 강제하는 검사는 없다.
- **개선 (VERIFIED)** — `_env_path` 는 `expanduser` 만 하고 상대 경로는 그대로 둔다. `MSA_STATE=state2` 처럼 상대 경로를 주면 현재 작업 디렉터리 기준이 되어, cron 처럼 작업 디렉터리가 다른 실행에서 다른 곳을 가리킨다. 저장소 루트 기준으로 해석하거나 절대 경로를 요구하는 선택지가 있다.
- **좋은 점** — `paths()` 를 매 호출 평가로 둔 결정이 테스트 격리와 `msa demo` 의 환경 전환을 가능하게 한다. `case_studies` 독스트링이 2026-10-05 의 "few-shot 없음" 사건 원인을 기록한다.
- **좋은 점** — `fred_api_key` 가 공백만 있는 키도 없음으로 본다.

## 테스트

- `tests/test_config.py` — 기본값, 환경변수 덮어쓰기·`~` 확장, 빈 값 폴백, 키 없음 예외, 키 공백 제거, 스토어 지연 보고.
- `tests/test_foundation.py::test_paths_properties_are_the_existing_names`, `::test_rel_is_repo_relative_or_absolute`.
- 공백: `rel` 의 심볼릭 링크 경로, `MSA_STATE` 가 상대 경로인 경우를 보는 테스트가 없다.
