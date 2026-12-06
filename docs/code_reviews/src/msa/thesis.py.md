# src/msa/thesis.py

thesis 객체의 공용 모듈이다. `docs/specs/thesis.schema.yaml` 의 enum 들(`AXES`·`AXIS_VERDICTS`·`GATE_STATUS`·…), `*.thesis.yaml` 읽기/쓰기, `asof` 이하 최신 논지 찾기(`find_thesis`·`all_theses`), 명단 머리 요약(`ThesisHead`·`thesis_head`), 논지 표류 diff(`thesis_diff`)를 담는다.
L3 가 만들고 L4 명단·L5 입력·운영(저널·기각 대장)·일간 다이제스트가 읽는 논지의 단일 접점이다. 계층 패키지를 임포트하지 않는다(그들이 이것을 임포트한다).

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `AXES`·`AXIS_VERDICTS`·`JUDGED_VERDICTS`·`INVALIDATION_ACTIONS`·`TRIGGER_STATUS`·`INVALIDATION_STATUS`·`GATE_STATUS`·`REJECTION_PATHS`·`UNIT_SERIES_SOURCES`·`RELIABILITY`·`CONFIDENCE_PROVENANCE` | 문자열 튜플 | enum | — | `l3/gates.py`, `l3/roles.py`, `l3/schema.py`, `l35/balance.py`, `l5/inputs.py`, `ops/ingest.py`, `ops/state_files.py`, `ops/journal.py`, `ops/thesis.py` |
| `SPEC_PATH`·`load_spec` | `(path=SPEC_PATH) -> dict` (lru_cache) | 스키마 YAML | `OSError`, `AssertionError` | `l3/schema.py` |
| `THESIS_SUFFIX`·`thesis_filename` | `(theme_id) -> str` | `<theme>.thesis.yaml` | — | `l3/contracts.py`, `pipeline/run.py`, 테스트 |
| `read_thesis_yaml` | `(path) -> dict` | 최상위 매핑 | `ValueError`(매핑 아님), `yaml.YAMLError`, `OSError` | `cli.py`, `l3/contracts.py`, `l5/inputs.py`, `ops/ingest.py`, `pipeline/daily.py`, `pipeline/run.py`, `thesis_head` |
| `theses_in` | `(round_dir) -> list[Path]` | 라운드의 thesis 파일, 이름순 | — | `ops/ingest.py`, `all_theses` |
| `all_theses` | `(asof, root=None) -> list[ThesisHead]` | 테마마다 최신 논지 머리, 테마 id 순 | `thesis_head` 와 같음(읽기 실패는 머리로 접힌다) | `cli.py`(`balance`), `pipeline/daily.py` |
| `theme_of` | `(path) -> str` | 테마 id | — | `ops/ingest.py` |
| `gate_status` | `(thesis) -> str \| None` | `gate_result.status` | — | `ops/ingest.py`, `pipeline/run.py` |
| `dump_thesis_yaml` | `(path, thesis) -> Path` | 쓴 경로 | `OSError` | `l3/pipeline.py`(가져옴), 테스트 |
| `find_thesis` | `(theme_id, asof, root=None) -> Path \| None` | `asof` 이하 날짜 디렉터리 중 최신의 thesis | — | `cli.py`, `pipeline/daily.py`, `thesis_head` |
| `NO_THESIS_NOTE` | str | 논지 없음 문장 | — | `l4/picks.py`, `pipeline/daily.py` |
| `ThesisHead` | frozen dataclass + `found`·`eligible`·`lines()` | 명단 머리 | — | `l4/picks.py`, `pipeline/daily.py`, 테스트 |
| `thesis_head` | `(theme_id, asof, root=None) -> ThesisHead` | 머리(없으면 `found=False`) | 던지지 않는다(읽기 실패는 `trusted=False` 머리) | `l4/picks.py`, `pipeline/daily.py`, `all_theses` |
| `DIFF_FIELDS`·`thesis_diff` | `(prior, current) -> dict` | 필드별 변경, 축 판정·게이트 변경, `drift_suspect` | — | `l3/pipeline.py`, `tests/test_l3_pipeline.py` |

## 데이터 흐름

- 입력: `state/theses/<YYYY-MM-DD>/<theme>.thesis.yaml`(`paths().theses`), `docs/specs/thesis.schema.yaml`.
- 변환:
  - `find_thesis`: 날짜로 파싱되는 디렉터리만, 이름 내림차순, `name <= asof`(ISO 문자열 비교), 처음 발견한 파일.
  - `all_theses`: 같은 규칙으로 라운드를 내림차순 순회하며 테마마다 처음 만난 것(최신)으로 `thesis_head` 를 만든다.
  - `thesis_head`: YAML → `claim`·`mechanism`·`invalidations[].observable`·`horizon_months`·`cycle_confidence`·`gate_result.{status, portfolio_eligible, rule, l4_survival_filter}` 를 뽑고, `trusted = bool(cycle_confidence_by) and cycle_confidence_terms is not None`, `source = rel(f)`.
  - `ThesisHead.lines`: claim 은 앞에서 220자, mechanism 은 **뒤에서** 220자(결론이 끝에 오므로), 무효화 조건 최대 4개, 자른 것은 "… 외 N개" 로 적는다.
  - `thesis_diff`: `DIFF_FIELDS` 별 전후, triggers·invalidations 는 observable 문자열 집합 차, 축 판정·게이트 상태 변화, "invalidations 가 빠졌는데 claim 은 그대로" 면 `drift_suspect`.
- 출력: dict·`ThesisHead`·경로. `dump_thesis_yaml` 만 파일을 쓴다(`yaml.dump(..., allow_unicode, sort_keys=False, width=110)`, C 덤퍼가 있으면 사용).
- PIT: "asof 이후에 쓰인 논지는 찾지 않는다" — 디렉터리 이름(라운드 날짜) ≤ asof 로 거른다.

## 불변식·규칙

- `CLAUDE.md` §5: `lines()` 가 무효화 조건이 비면 "스키마상 있을 수 없다 (CLAUDE.md §5)" 경고를 찍는다. `thesis_diff` 가 무효화 조건 제거를 "무효화 회피 의심(05 §6)" 으로 표시한다.
- `CLAUDE.md` §2: 자른 것은 잘랐다고 적는다(`_clip`·`_clip_tail`·"외 N개"). 읽지 못한 논지를 "없음" 이나 "판별 결과 편입 불가" 로 세탁하지 않는다(`trusted=False` 머리).
- 편입 판정은 `eligible = portfolio_eligible and trusted` 하나로 읽는다 — 산출 주체 표기 없는 논지(손으로 쓴 확신도)는 편입으로 세지 않는다(2026-08-25 `commodity_chem` 사건).
- PIT 규약: `find_thesis`·`all_theses` 의 디렉터리 규칙이 같아야 한다(독스트링이 명시, 2026-09 리뷰에서 표류를 고쳤다).

## 심층 리뷰

- **버그 의심 (VERIFIED)** — `thesis_diff` 의 축 판정 비교가 **현재 쪽 키만** 돈다:
  `ax_changed = {k: {...} for k in ca if pa.get(k) != ca.get(k)}`. 이전 논지에 있던 축이 현재 `axis_verdicts` 에서 빠지면(예: 축 하나가 판정에서 사라짐) 변경으로 잡히지 않는다. 축이 사라지는 것은 판정 근거가 줄어든 것이라 표류 추적이 가장 놓치면 안 되는 종류다. `set(pa) | set(ca)` 를 돌아야 한다.
- **위험 (VERIFIED)** — `read_thesis_yaml` 은 `CSafeLoader` 로 읽어 중복 키를 조용히 마지막 값으로 덮는다. 같은 저장소의 `io.load_yaml_mapping` 이 이것을 §2 위반으로 막는 것과 대조된다. 파이프라인이 쓴 파일은 dict 덤프라 중복이 없지만, 사람 논지(`--human-theses`)나 손으로 고친 파일에 `invalidations:` 가 두 번 있으면 앞 목록이 사라진 채 Tier-1 스탑의 근거(§5)로 쓰인다.
- **위험 (VERIFIED)** — `thesis_head` 의 읽기 실패 분기가 `source=str(f)` 로 **절대 경로**를 머리에 싣는다. 정상 분기는 `source=rel(f)` 다. 이 문자열은 `lines()` 를 통해 다이제스트·명단 리포트(커밋되는 README 블록 포함 가능)에 그대로 찍힌다.
- **개선 (VERIFIED)** — `thesis_head` 는 형 검사가 느슨하다. `portfolio_eligible` 이 문자열 `"false"` 면 `bool("false")` 가 True 이고, `horizon_months: true` 는 `isinstance(True, int)` 라 `1` 이 된다. 스키마 검증(`l3/schema.py`)을 통과한 파일에서는 생기지 않지만, 이 함수는 사람 논지·옛 형식 파일도 읽는다는 것이 존재 이유다(`trusted` 필드 주석). 편입 판정 필드만큼은 `is True` 로 읽는 편이 안전하다.
- **개선 (VERIFIED)** — `all_theses` 는 테마마다 `thesis_head(t, asof, root=r)` 를 부르고 그것이 다시 `find_thesis` 로 디렉터리 전체를 훑는다. 테마 N·라운드 M 이면 O(N·M) 디렉터리 순회다. 이미 찾은 파일 경로를 넘기면 한 번으로 줄고, "두 규칙이 같아야 한다" 는 표류 위험도 사라진다.
- **개선 (VERIFIED)** — `load_spec` 은 `assert isinstance(obj, dict)` 로 형을 확인한다. `-O` 에서 사라진다. `lru_cache` 가 반환 dict 를 공유하므로 호출자가 고치면 캐시가 오염된다 — 독스트링이 "호출자는 고치지 않는다" 로만 막는다.
- **좋은 점** — `mechanism` 을 뒤에서 자르는 결정(2026-08-26 `shipping_container` 실측), `gate` 와 `portfolio_eligible` 을 구분한 필드 주석, 읽기 실패를 `trusted=False` 로 내려 "판별 결과 편입 불가" 로 세탁되지 않게 한 처리(2026-09 리뷰)가 모두 사건 기록과 함께 남아 있다.

## 테스트

- `tests/test_thesis.py` — 읽기 실패 논지는 `trusted=False`, 날짜가 아닌 라운드 디렉터리 건너뛰기.
- `tests/test_l3_pipeline.py` — `thesis_head`·`ThesisHead`·`thesis_diff`·`dump_thesis_yaml`.
- `tests/test_l4_picks_report.py`·`tests/test_l5_portfolio.py`·`tests/test_ops_ingest.py`·`tests/test_pipeline_assemble.py`·`tests/test_pipeline_run.py` — 파일명·덤프·머리 사용.
- 공백: 축이 사라지는 `thesis_diff` 경우, `find_thesis` 의 `asof` 경계(같은 날짜 디렉터리), 중복 키를 가진 사람 논지, 문자열 `"false"` 편입 필드를 보는 테스트가 없다.
