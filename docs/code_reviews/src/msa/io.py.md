# src/msa/io.py

파일 입출력 공용 모듈이다. 중복 키를 거부하는 YAML 매핑 로더, dataclass → 평문 변환(`to_plain`), JSON/YAML 덤프, 스냅샷 디렉터리 쓰기(`write_snapshot`), 프로세스 간 디렉터리 잠금(`dir_lock`), 캐시 키용 코드 지문(`code_fingerprint`)을 제공한다.
직렬화 규약(들여쓰기 1·비ASCII 그대로·`default=str`)을 한 곳에 고정해 `msa ops reproduce` 의 바이트 대조가 깨지지 않게 하는 것이 핵심 목적이다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `load_yaml_mapping` | `(path, *, required_keys=(), err=ValueError) -> dict` | 최상위 매핑 | `err`(파일 없음·중복 키·매핑 아님·필수 키 없음); **문법 오류는 `yaml.YAMLError` 그대로** | `themes.py`, `l5/inputs.py` |
| `to_plain` | `(obj, *, drop=frozenset()) -> Any` | dataclass/dict/list/tuple/Enum/date/numpy 스칼라를 평문으로 | 없음 | `ops/check.py`, `ops/journal.py`, `ops/state_files.py`, `yaml_text` |
| `dump_json` | `(path, obj) -> Path` | 쓴 경로 | `OSError`, `TypeError`(직렬화 불가 — `default=str` 로 대부분 회피) | `l1/backtest.py`, `l1/cache.py`, `l1/structures.py`, `l4/backtest.py`, `l4/structures.py`, `write_snapshot` |
| `yaml_text` | `(obj) -> str` | `safe_dump(to_plain(obj), allow_unicode, sort_keys=False, default_flow_style=False)` | `yaml.representer.RepresenterError`(표현 불가 객체) | `ops/ingest.py`, `ops/journal.py`, `dump_yaml` |
| `dump_yaml` | `(path, obj) -> Path` | 쓴 경로 | 위와 같음 | `l3/pipeline.py`, `l5/positions.py`, `ops/check.py`, `ops/state_files.py` |
| `write_snapshot` | `(out_dir, *, frames=None, texts=None, jsons=None) -> Path` | 디렉터리 | `OSError` | `cli.py`, `l1/scan.py`, `l1/structures.py`, `l3/pipeline.py`, `l4/backtest.py`, `l4/picks.py`, `l4/structures.py`, `l5/run.py`, `ops/check.py`, `pipeline/assemble.py`, `pipeline/daily.py`, `pipeline/run.py` |
| `dir_lock` | `(directory, name=".lock")` 컨텍스트 매니저 | — | `OSError` | `l3/pipeline.py` |
| `code_fingerprint` | `(*modules: str) -> str` | 정렬된 모듈 소스 바이트의 sha256 앞 12자 | `OSError`(소스 못 찾음·못 읽음) | `l1/panel.py`, `l4/backtest.py`, `l4/features.py` |

## 데이터 흐름

- 입력: YAML/소스 파일(UTF-8), 호출자가 넘기는 dataclass·dict·DataFrame.
- 변환:
  - `load_yaml_mapping`: `read_text(utf-8)` → `_NoDuplicateKeyLoader`(SafeLoader 하위) → 매핑 검사 → 필수 키 검사 → `dict` 사본.
  - `to_plain`: numpy 스칼라 → `.item()`, dataclass → `asdict` 재귀, dict 는 `drop` 키를 모든 깊이에서 제거, tuple → list, Enum → 값(str 계열은 `str(obj)`), `date`/`datetime` → `isoformat()`.
  - `write_snapshot`: 프레임은 `to_csv(path)`(인덱스 포함), 텍스트는 UTF-8, JSON 은 `dump_json`.
- 출력: 호출자가 지정한 경로의 파일들. 모든 쓰기는 `write_text` 직접 쓰기이고 원자적이지 않다.
- `dir_lock`: POSIX 는 `fcntl.flock(LOCK_EX)`, Windows 는 첫 바이트 `msvcrt.locking(LK_LOCK)` 를 성공할 때까지 반복. 잠금 파일은 지우지 않는다.

## 불변식·규칙

- `CLAUDE.md` §2: `_NoDuplicateKeyLoader`(중복 키를 조용히 덮어쓰지 않음), `dir_lock`(늦게 쓴 쪽이 먼저 쓴 행을 지우는 무음 손실 방지), `code_fingerprint`(지문을 못 만들면 예외 — 만든 척하지 않음).
- 직렬화 규약 고정 — `msa ops reproduce` 바이트 대조(`docs/10` §5).

## 심층 리뷰

- **위험 (VERIFIED)** — `load_yaml_mapping` 은 `yaml.constructor.ConstructorError` 만 `err` 로 바꾼다. 들여쓰기·괄호가 깨진 파일은 `yaml.scanner.ScannerError`/`yaml.parser.ParserError` 로 올라오고, 이들은 `MsaError` 가 아니므로 `cli_guard` 를 지나 트레이스백이 된다. `ThemeSpecError` 같은 계층 예외를 기대하는 호출자(`themes.load_themes`)도 다른 예외 형을 받는다. `except yaml.YAMLError` 로 넓히는 것이 맞다(같은 교훈이 `src/msa/thesis.py::thesis_head` 주석에 이미 기록돼 있다).
- **위험 (VERIFIED)** — 중복 키 보호는 이 함수를 거치는 파일에만 적용된다. `src/msa/thesis.py::read_thesis_yaml`(CSafeLoader), `src/msa/cli.py::journal_new`(`yaml.safe_load`), `src/msa/l4/analyst.py::read` 는 기본 로더를 써서 중복 키를 마지막 값으로 덮어쓴다. 특히 `journal new --from` 입력은 append-only 기록(§6)이 되므로 보호가 가장 필요한 곳이다.
- **개선 (VERIFIED)** — `_NoDuplicateKeyLoader.construct_mapping` 은 `seen` 을 리스트로 두고 `in` 으로 찾는다(O(n²)). 해시 불가능 키를 견디기 위한 선택으로 보이며, 설정 파일 규모에서는 문제가 없다. 또 이 검사는 병합 키(`<<`) 평탄화 전에 돌아 병합으로 들어온 키와 직접 키의 충돌은 보지 않는다 — 병합 덮어쓰기는 YAML 의 정상 용법이므로 맞는 동작이다.
- **위험 (VERIFIED)** — `dump_json`·`dump_yaml`·`write_snapshot` 은 `write_text` 로 바로 쓴다. 쓰는 도중 프로세스가 죽으면 잘린 파일이 남고, 다음 실행이 그것을 정상 산출물로 읽을 수 있다. `src/msa/data/store.py::etf_prices` 는 임시 파일 + `os.replace` 패턴을 이미 쓰고 있어 같은 방식을 여기 적용할 수 있다.
- **위험 (VERIFIED, Windows 전용)** — Windows `_lock` 은 `except OSError: continue` 로 무한 반복한다. 잠금 경합(`EDEADLK`)이 아니라 다른 OSError(잘못된 파일 핸들 등)여도 영원히 돈다. 경합 오류 번호만 재시도하고 나머지는 올려야 한다.
- **개선 (VERIFIED)** — `to_plain` 은 dict 의 **키**를 변환하지 않는다. `date`·Enum·numpy 키가 들어오면 `yaml.safe_dump` 가 `RepresenterError` 를 낸다. `set`/`frozenset` 도 그대로 남아 safe_dump 가 실패한다. 또 `np.datetime64` 는 `np.generic` 이므로 `.item()` 이 나노초 정수(`int`)가 될 수 있다. 현재 호출자의 데이터 모양에서는 드러나지 않은 잠재 결함이다.
- **개선 (VERIFIED, 잠재)** — Enum 분기 `str(obj) if isinstance(obj, str) else obj.value` 는 `StrEnum` 에서만 값 문자열을 낸다. `class X(str, Enum)` 혼합형은 Python 3.11+ 에서 `str()` 이 `"X.MEMBER"` 를 돌려준다. 현재 src 에 `(str, Enum)` 혼합형은 없다(grep 확인). 모든 Enum 에 `obj.value` 를 쓰면 이 함정이 사라진다.
- **좋은 점** — `code_fingerprint` 가 소스를 못 찾으면 예외를 던진다. 캐시가 낡은 코드의 패널을 조용히 재사용하는 실패(2026-08-26 리뷰)를 막는다. `fcntl` 을 플랫폼 분기 안에서 임포트해 Windows 에서 모듈 임포트가 죽지 않게 했다(#19).

## 테스트

- `tests/test_foundation.py` — `to_plain`, `dump_json`/`dump_yaml`/`write_snapshot`, `load_yaml_mapping` 필수 키와 사용자 예외.
- `tests/test_l3_claude_code.py` — `dir_lock` 사용.
- `tests/test_l4_backtest.py` — `code_fingerprint` 가 모듈마다 다른지.
- 공백: **중복 키 거부(`_NoDuplicateKeyLoader`)를 직접 보는 테스트가 없다**(tests 에서 `중복 키`·`ConstructorError` grep 0건). YAML 문법 오류가 `err` 로 바뀌는지, `dir_lock` 의 실제 두 프로세스 경합도 테스트되지 않는다.
