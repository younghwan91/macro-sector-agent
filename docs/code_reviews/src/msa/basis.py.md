# src/msa/basis.py

필터 상수의 **근거 레지스트리**다. 종목·테마를 자르거나 게이트를 쥐거나 순서를 만드는 상수마다 `Citation`(외부 1차 출처)·`Derived`(다른 선언값의 산술)·`NoBasis`(근거 없음 — 찾아봤고 없었다) 중 하나를 붙이고, 테스트가 레지스트리 값과 살아 있는 상수 값의 일치를 강제한다.
`msa ops why` 가 이것을 사람에게 보여 준다. 파이프라인 계층 밖의 메타 모듈이며, 등록 대상은 L1·L3·L4·L5·트리아지·운영 상수다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `Citation` | frozen dataclass(`source, url, quote, match, exact=True, verified=""`) | — | — | `cli.py`(`ops why`), `tests/test_basis.py` |
| `Derived` | frozen dataclass(`frm, why`) | — | — | 위와 같음 |
| `NoBasis` | frozen dataclass(`note, searched=""`) | — | — | 위와 같음 |
| `Basis` | `Citation \| Derived \| NoBasis` | 타입 별칭 | — | — |
| `Entry` | frozen dataclass(`module, value, basis, role="", tags=()`) | — | — | 같은 파일 |
| `BASES` | `dict[str, Entry]` (39개) | 레지스트리 | — | `cli.py`, `tests/test_basis.py`, `tests/test_hedge_fund_invariants.py` |
| `FILTER_CONSTANTS` | `tuple[str, ...]` | 근거가 필수인 상수 이름 | — | `tests/test_basis.py`, 같은 파일 |
| `live_value` | `(module, name) -> Any` | `getattr(import_module(module), name)` | `ImportError`·`AttributeError` | `render`, `render_table`, `tests/test_basis.py` |
| `resolve` | `(name) -> Entry \| None` | 항목 | — | `render` |
| `missing` | `() -> tuple[str, ...]` | `FILTER_CONSTANTS` 중 `BASES` 에 없는 것 | — | `tests/test_basis.py` |
| `render` | `(name) -> str` | `msa ops why <NAME>` 출력 | `live_value` 의 임포트 오류 | `cli.py` |
| `render_table` | `() -> str` | 전체 현황 표 | 같음, `KeyError`(목록에 있고 레지스트리에 없으면) | `cli.py` |
| `weakest_links` | `() -> tuple[str, ...]` | `NoBasis` 이면서 `hard`/`gate` 태그인 상수 | — | `cli.py`(`--weak`), `tests/test_basis.py` |

## 데이터 흐름

- 입력: 모듈 안의 정적 레지스트리. `live_value` 가 `msa.l1.scoreboard`·`msa.l3.gates`·`msa.l4.axes`·`msa.l4.risk`·`msa.l4.analyst`·`msa.l5.optimize`·`msa.l5.risk`·`msa.l2.regime`·`msa.l35.balance`·`msa.vendor.redflags`·`msa.triage`·`msa.ops.readme_block` 을 **지연 임포트**한다.
- 변환: `render` 는 항목 종류에 따라 원문·URL·유도식·조사일을 한 상수당 여러 줄로 편다. `render_table` 은 종류별 개수(인용·유도·근거없음·미조사)를 센다.
- 출력: 문자열. 파일·네트워크 없음(URL 은 표시만 하고 열지 않는다).

## 불변식·규칙

- `CLAUDE.md` §1 의 실행 장치다: "임계값은 도메인 근거에서 오거나, 없으면 그렇다고 적는다." `NoBasis` 를 쓰는 것은 위반이 아니라 규칙을 지킨 결과이며, 근거가 없다고 데이터에 맞춰 값을 옮기는 것이 금지된 탐색이다(머리말).
- 테스트가 강제하는 두 가지: (1) `FILTER_CONSTANTS` 의 상수는 반드시 항목이 있다(`missing()` 이 비어야 한다), (2) 레지스트리 값 == 살아 있는 값. 값만 바꾸고 근거를 안 고치면 CI 가 막는다.
- 판별은 문자열 `role` 이 아니라 `tags`(`hard`·`gate`·`off`)로 한다 — 역할 문장을 다듬다가 판별이 바뀌지 않게.
- 트리아지 상수는 아무것도 자르지 않으므로 `hard`/`gate` 태그를 붙이지 않는다(주석).

## 심층 리뷰

- **개선 (VERIFIED)** — `weakest_links` 의 조건이 중복이다.
  `if isinstance(e.basis, NoBasis)` 다음 줄에 `if isinstance(e.basis, NoBasis) and {"hard", "gate"} & set(e.tags)` 가 다시 온다. 결과는 같고 해롭지 않지만, 누가 한 줄만 고치면 의도와 다른 필터가 된다.
- **위험 (VERIFIED, 설계 한계)** — 레지스트리 키가 **상수 이름 하나**다(`BASES: dict[str, Entry]`). 서로 다른 모듈에 같은 이름의 상수가 생기면(예: L4 와 L5 가 각자 `MIN_CONFIDENCE` 를 갖는 경우) 한쪽만 등록할 수 있다. 지금은 `MIN_CONFIDENCE`(L5)와 `PORTFOLIO_MIN_CONFIDENCE`(L3)처럼 이름을 다르게 두어 피했다. 키를 `(module, name)` 으로 하면 충돌이 구조적으로 사라진다.
- **개선 (VERIFIED)** — 근거 표기의 범위가 스칼라 임계로 한정된다. `src/msa/themes.py::BLOCK_WEIGHTS`(L1 블록 가중치, §1 이 이름으로 지목한 바로 그 값)와 `triage.TRIAGE_WEIGHTS`·`R_WEIGHTS`, L4 `AXIS_WEIGHTS` 는 레지스트리에 없다. `src/msa/triage.py` 머리말이 "배분 벡터의 근거는 스펙이 문장으로 진다" 고 이 결정을 적고 있고 `NOTE_TRUST`·`REGIME_TILT` 같은 dict 값은 등록돼 있어, 벡터를 못 넣는 기술적 이유는 없다. §1 이 가장 먼저 지목한 L1 블록 가중치가 "값 == 근거" 대조 밖에 있다는 점은 기록해 둘 가치가 있다(`docs/02` §7 표가 근거를 문장으로 진다).
- **개선 (VERIFIED)** — CLI 의 `--missing` 과 이 모듈의 `missing()` 은 이름이 같지만 뜻이 다르다. `missing()` 은 "레지스트리 항목이 없는 필터 상수" 이고, `msa ops why --missing` 은 "`NoBasis` 항목" 을 나열한다(`src/msa/cli.py::ops_why`). 모듈 머리말의 사용 예(`msa ops why --missing  # 근거 없는 필터 상수 목록`)는 CLI 쪽 뜻이다.
- **위험 (SUSPECTED)** — `render`·`render_table` 은 `live_value` 로 계층 모듈을 임포트한다. 그 모듈의 임포트가 실패하면(예: 선택 의존성 부재) `msa ops why` 전체가 트레이스백으로 죽는다. 근거를 보는 명령이 계층 코드의 건강에 묶여 있다.
- **좋은 점** — `Citation.verified`·`NoBasis.searched` 가 "출처 이름을 아는 것" 과 "그 문장이 거기 있음을 확인한 것", "안 찾아본 것" 과 "찾아도 없는 것" 을 구분한다. `Citation.exact=False` 가 인용 값과 우리 값의 차이를 숨기지 않게 한다(`MDD_K`, `STREAK_YEARS`).
- **좋은 점** — `CONF_CAP_ON_DEATH` 를 벌거벗은 0.35 에서 `PORTFOLIO_MIN_CONFIDENCE − DEATH_MARGIN` 유도로 바꿔 근거 없는 자유도를 하나 줄인 기록이 항목 안에 있다.

## 테스트

- `tests/test_basis.py` — 필터 상수마다 항목 존재, 값 일치, 근거 종류의 필드, 역할 태그, 조사 여부 구분, 인용 대조일, `weakest_links` 집합(`{"POOL_MIN", "MATURITY_WALL_EXCLUDE"}`), 같은 값의 단일 출처(`is` 비교).
- `tests/test_hedge_fund_invariants.py` — `BASES` 사용.
- 공백: `render`·`render_table` 출력과 `msa ops why` CLI 경로(`--weak`·`--missing`·`--unsearched`)를 직접 보는 테스트가 없다.
