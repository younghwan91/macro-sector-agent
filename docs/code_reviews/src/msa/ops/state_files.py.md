# src/msa/ops/state_files.py

`state/positions.yaml` · `watchlist.yaml` · `rejections.yaml` 의 타입 있는 로드/저장 모듈이다. 스키마 위반은 `StateFileError` 로 거부하고, 기각 대장은 저장할 때마다 직전 파일과 대조해 "행 삭제 · 기각 시점 필드 변경 · 채워진 `r_*` 변경" 을 막는다.
파이프라인에서는 L5(`l5/positions.py` 가 `Position` 등을 import), 점검(`ops/check.py`), 적재(`ops/ingest.py`), 분기 갱신(`cli.py` `rejections-update`)이 공유하는 파일 계약이다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `Role`, `PositionStatus`, `TpLevelName`, `Tier2Basis`, `WatchReason` + `ROLES` 등 튜플 | Literal 과 `get_args` | — | — | `ops/journal.py`(ROLES, TP_LEVELS), `l5/positions.py` |
| `StateFileError`, `ImmutableRowChanged` | 예외 | — | — | 호출자 전반 |
| `LadderStep`, `TpLevel`, `Position` | dataclass (`avg_price`, `tp1_filled`, `filled`) | — | — | `ops/check.py`, `l5/positions.py` |
| `position_from_dict(d)` | 검증·변환 | `Position` | `StateFileError` | `load_positions` |
| `PositionsFile` | `open_positions()`, `proposed_positions()` | — | — | `ops/check.py`, `l5/positions.py` |
| `load_positions(path)` | 파일이 없으면 빈 목록 | `PositionsFile` | `StateFileError`, `yaml.YAMLError` | `ops/check.py` |
| `save_positions(path, pf)` | YAML 저장 | `None` | `OSError` | tests (운영에서는 기계가 쓰지 않는다) |
| `WatchItem`, `watch_from_dict`, `load_watchlist`, `save_watchlist` | 관찰 목록 | — | `StateFileError` | `ops/ingest.py` |
| `IMMUTABLE_FIELDS`, `FILLABLE_FIELDS` | 대장 필드 분류 | — | — | 내부 |
| `Rejection` | 대장 한 행 + `key` | — | — | `ops/ingest.py`, `ops/rejections.py`, `l3.gates.rejection_row`(필드 순서 계약) |
| `rejection_from_dict`, `load_rejections` | 로드 | `list[Rejection]` | `StateFileError` | `ops/ingest.py`, `cli.py` |
| `check_rejections_append_only(previous, new)` | 불변 대조 | `None` | `ImmutableRowChanged`, `StateFileError` | `save_rejections`, tests |
| `save_rejections(path, rows)` | 대조 후 저장 | `None` | 위와 같음 | `ops/ingest.py`, `cli.py` |

## 데이터 흐름

- 입력: `state/*.yaml` (`yaml.safe_load`). 파일이 없으면 positions 는 빈 목록(`asof=date.today()`), 나머지는 빈 리스트다.
- 변환: 필수 키는 `msa.coerce.require` 로 받는다(빈 문자열·NaN 도 "없음"). 날짜는 `_d` 가 형식이 틀리면 거부한다(`opt_date` 의 "모르면 None" 을 그대로 쓰지 않는다). `open`/`closed` 포지션은 `thesis_snapshot`·`journal_entry` 가 필수이고 `proposed` 만 비울 수 있다.
- 출력: `dump_yaml` (`msa.io`) → `write_text`. **임시 파일 + rename 이 아니다.**
- 멱등성: `save_rejections` 는 같은 행으로 다시 저장해도 통과한다. 대조는 **디스크에 있는 직전 파일**을 기준으로 한다.

## 불변식·규칙

- docs/09 §4 기각 대장: 행 추가는 자유, `IMMUTABLE_FIELDS` 는 바꿀 수 없음, `r_12m`·`r_24m` 은 null → 값 한 번. `axis_verdicts` 도 불변으로 본다.
- §2: 틀린 날짜·enum 밖 값·빈 `waiting_condition`("관찰이 아니라 방치") 을 거부한다. 최상위 키가 틀리면 `KeyError` 가 아니라 깨끗한 오류를 낸다.
- §8: `positions.yaml` 은 사람이 쓴다. 기계는 `save_positions` 를 운영 경로에서 부르지 않는다(L5 는 `positions-proposal.yaml` 을 따로 쓴다).

## 심층 리뷰

1. **위험 · VERIFIED** — 대장의 불변성 보장이 디스크의 직전 파일에 기댄다. `save_rejections` 는 `previous = load_rejections(path)` 로 **지금 파일**과만 대조한다. 그런데 쓰기는 `dump_yaml` → `Path.write_text` 라 원자적이지 않다. 쓰다가 죽어 파일이 잘리면 다음 `load_rejections` 는 YAML 오류(시끄러움)를 내거나, 운이 나쁘면 앞쪽 행만 담긴 유효한 YAML 을 읽는다. 후자라면 그 잘린 목록이 새 기준이 되어 사라진 행의 삭제를 감지하지 못한다. 게다가 `state/rejections.yaml` 은 git 추적도 `.gitignore` 도 아니어서(`git ls-files state` 에 없다) 되돌릴 이력이 없다. 같은 디렉터리 임시 파일 + `os.replace` 한 번이면 막힌다.
2. **위험 · SUSPECTED** — 프로세스 간 잠금이 없다. 대장은 저장 직전에 다시 읽어 대조하므로 동시 갱신이 "행 삭제" 예외로 시끄럽게 실패한다(안전). 관찰 목록(`save_watchlist`)은 대조가 없어 늦게 쓴 쪽이 이긴다. `msa.io.dir_lock` 이 이 용도로 있는데 쓰이지 않는다.
3. **개선 · VERIFIED** — `opened_at=_d(_req(d, "opened_at", ctx), ctx) or date.min` 의 `or date.min` 은 도달하지 않는다(`_req` 가 빈 값을 거부하고 `_d` 가 틀린 형식을 거부한다). 죽은 코드인데, 언젠가 `_d` 가 `None` 을 돌려주게 바뀌면 `date.min` 이 조용히 들어가는 함정이 된다(docstring 이 바로 그것을 막으려 했다고 적는다).
4. **개선 · VERIFIED** — 수치 검증이 없다. `entry_price`, `target_weight`, `ladder[*].weight` 는 `float()` 만 거친다. `entry_price: 0` 이면 `check.check_position` 의 `close / pos.entry_price` 가 `ZeroDivisionError` 를 낸다. 사다리 비중 합이나 TP fraction 합(1.0)도 확인하지 않는다.
5. **개선 · VERIFIED** — `load_positions` 는 파일이 없을 때 `asof=date.today()` 를 넣는다. 로컬 날짜라 무해하지만, 백필 실행(`--asof` 과거)에서도 오늘 날짜가 찍힌다.
6. **좋은 점 · VERIFIED** — `Literal` 에 한 번 적고 `get_args` 로 런타임 튜플을 만들어 enum 이 두 곳에서 갈라지지 않게 했다. `Rejection` 의 필드 순서가 `l3.gates.rejection_row` 와의 계약이라고 적어 두었다.
7. **좋은 점 · VERIFIED** — `check_rejections_append_only` 가 채워진 `r_*` 의 변경까지 막는다. "사후 수익률을 고쳐 쓰는 순간 대장이 감사 기록이 아니게 된다" 는 원칙이 코드로 서 있다.

## 테스트

- `tests/test_ops_state_files.py` — positions 왕복·평단, 스키마 위반, watchlist 대기 조건, 대장 append-only, path enum·`cycle_confidence` 키 필수, 최상위 키 오류.
- 간접: `tests/test_ops_ingest.py`, `tests/test_ops_rejections.py`, `tests/test_ops_check.py`, `tests/test_l5_positions.py`, `tests/_synth_ops.py`.
- 빈 곳: (1) 잘린 대장 파일 뒤의 저장. (2) `entry_price: 0` 같은 수치 경계. (3) 관찰 목록 동시 갱신.
