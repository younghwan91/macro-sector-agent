# src/msa/ops/calibration.py

`cycle_confidence` 캘리브레이션 집계기다 (`docs/10-validation.md` §4 정본). 저널의 청산 항목(`type: exit`)에서 표본을 만들고 Brier, 구간 적중률, 표본 수 가중 기울기, λ 실측 근거를 낸다.
분기 케이던스(`msa ops calibration`, `msa run quarterly` 가 나열)에 속하고, 결과는 사람이 λ 를 바꿀지 판단하는 근거일 뿐 어떤 값도 자동으로 바꾸지 않는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `MIN_N` | `20` | — | — | 모듈 내부 |
| `BINS` | 4개 구간 `[0.5,0.6) … [0.8,1.0]` | — | — | `_bins` |
| `CONDITIONAL_CAVEAT` | 조건부 캘리브레이션 고지 | — | — | `render` |
| `Sample` | frozen dataclass + `resolved` | — | — | 내부, tests |
| `outcome(*, triggers_met, triggers_total, invalidations_fired, exit_via)` | docs/10 §4 의 o 규칙 | `0.0 / 0.5 / 1.0` | — | `samples_from_journal`, tests |
| `samples_from_journal(jdir)` | 청산 front matter → 표본 | `list[Sample]` | `yaml.YAMLError`(front matter 파손) | `run` |
| `BinStat`, `Calibration` | 결과 dataclass | — | — | 내부, tests |
| `weighted_slope(bins)` | 표본 수 가중 OLS 기울기 | `float \| None` | — | `calibrate`, tests |
| `calibrate(samples, label)` | 관문 두 개(N≥20, 3구간 이상) | `Calibration` | — | `run`, tests |
| `render(cals)` | 사람이 읽는 표 | `str` | — | `run` |
| `run(jdir)` | 전체·human·referee 세 묶음 | `(str, list[Calibration])` | — | `cli.py`(`ops_calibration`) |
| `to_json(cals)` | JSON 용 dict 목록 | `list[dict]` | — | `cli.py` |

## 데이터 흐름

입력: `journal/*.md` 의 YAML front matter 중 `type: exit` 인 것 (`journal.load_entries(jdir, "exit")`). DuckDB·네트워크·env 는 쓰지 않는다.

변환
1. 각 청산 항목에서 `cycle_confidence`, `triggers_met`, `triggers_total`, `invalidations_fired`, `exit_via`, `confidence_provenance` 를 읽는다. 변환이 실패하면 그 항목은 건너뛴다.
2. `outcome()` 으로 o 를 매긴다. 무효화 > 0 → 0, `time_stop` 이면서 트리거 0 → 0, 트리거 과반 → 1, 나머지 → 0.5(미결, N 에서 제외).
3. `calibrate`: 판정 완료 표본으로 Brier 를 계산하고 4구간으로 나눈다. N<20 이거나 점유 구간이 2개 이하면 결론 없음.
4. 기울기는 (구간 중앙값, 구간 적중률) 점을 구간 n 으로 가중한 최소자승이다. `λ ≈ clip(1 − slope, 0, 1)`.
5. `run` 은 전체·`human`·`referee` 세 묶음을 렌더한다.

출력: 이 모듈은 파일을 쓰지 않는다. CLI 가 `state/calibration/<오늘>.txt` · `.json` 을 쓴다 (`date.today()`, 로컬 날짜). 같은 날 재실행하면 덮어쓰므로 멱등이고, 원자적 쓰기는 아니다.

## 불변식·규칙

- §1: λ 는 "실측 근거" 로만 낸다. `render` 마지막 줄이 "이 수치로 임계값·가중치·K·C6 을 조정하지 않는다" 를 박는다. 기울기 방식이 docstring 에 고정돼 있다.
- §7: 출력은 캘리브레이션 Brier 와 구간 적중률이다. 규칙이 허용하는 "전향적 기록" 에 해당하고 수익률은 없다. `realized_return` 은 읽지 않는다.
- 조건부 고지: `CONDITIONAL_CAVEAT` 가 출력 머리에 항상 붙는다 (편입 표본만 있다는 사실).

## 심층 리뷰

1. **위험 · VERIFIED** — `samples_from_journal`: `except (KeyError, TypeError, ValueError): continue` 는 불완전한 청산 항목을 **세지 않고** 버린다. 주석은 "손으로 쓴 파일이면 건너뛴다" 고 하지만 버린 수가 출력 어디에도 남지 않는다. 표본이 20개 근처일 때 이 차이가 "결론 없음" 과 "기울기 산출" 을 가를 수 있으므로 §2 에 어긋난다. `journal.load_entries` 도 front matter 가 없는 파일을 같은 방식으로 버린다.
2. **위험 · VERIFIED** — `c < 0.5` 표본은 `n` 과 Brier 에는 들어가지만 어느 구간에도 속하지 않는다 (`BINS` 가 0.5 부터 시작). `reason` 에 그 수를 적는 것은 좋지만, 구간 점유 수 `occupied` 는 이 표본을 빼고 세므로 "N ≥ 20" 관문을 `c<0.5` 표본으로 채울 수 있다. 예를 들어 판정 완료 20개 중 5개가 `c<0.5` 라면 구간 표본은 15개뿐인데 결론이 난다.
3. **개선 · VERIFIED** — `outcome` 의 o=1 규칙은 문서의 "horizon 안에 충족" 을 보지 않는다. 문서 정의와 코드 정의가 다르다. `ExitRecord.horizon_elapsed` 가 있는데도 쓰이지 않는다.
4. **개선 · VERIFIED** — `cycle_confidence: null`(산출되지 않음)인 청산 항목은 `float(None)` 이 `TypeError` 를 내서 조용히 빠진다. `ExitRecord.validate` 가 `[0,1]` 을 요구하므로 기계 경로로는 생기지 않지만, 손으로 쓴 항목에서는 위 1번과 같은 문제가 된다.
5. **좋은 점 · VERIFIED** — 결론 없음이 기본값이고 (`base = Calibration(... conclusive=False ...)`), 두 관문을 모두 지나야 `replace(base, slope=…)` 로 기울기를 채운다. 실패하면 닫힌 쪽으로 떨어진다.
6. **좋은 점 · VERIFIED** — 산출 주체(`human`/`referee`)별로 나눠 집계한다. `docs/09` §2 가 주체 기재를 요구하는 이유와 맞는다.

## 테스트

- `tests/test_ops_calibration.py` — o 규칙, N<20 결론 없음, 20+ 표본의 가중 기울기, 구간 몰림 결론 없음, 기울기 수학.
- 빈 곳: 불완전 청산 항목이 섞였을 때 건너뛴 수가 보고되는지(현재 보고하지 않음)를 확인하는 테스트가 없다. `c<0.5` 표본이 N 관문을 채우는 경우도 테스트가 없다.
