# src/msa/ops/thesis.py

운영 계층이 thesis 객체를 저장·대조하는 데 필요한 만큼만 검증(`validate_thesis` → `ThesisInvalid`)하고, 저널 스냅샷 두 개를 점 경로로 평탄화해 필드 단위 diff(`diff_thesis`, `render_diff`)를 낸다. enum 은 `msa.thesis` 에서 다시 내보낸다.
파이프라인에서는 저널 쓰기(`ops/journal.py` 의 `_thesis_problems`, `write_record` 의 diff, `thesis_drift`)의 하위 부품이다. L3 의 스펙 기반 검증기(`msa.l3.schema.validate_thesis`)와는 예외 종류와 문구가 달라 따로 둔다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `AXES`, `AXIS_VERDICTS`, `CONFIDENCE_PROVENANCE`, `INVALIDATION_ACTIONS`, `INVALIDATION_STATUS`, `REJECTION_PATHS`, `TRIGGER_STATUS` | `msa.thesis` 재수출 | — | — | 옛 importer, tests |
| `ThesisInvalid` | `RefusedInput, ValueError` | — | — | `ops/journal.py`(`load_snapshot` 도 이것을 던진다) |
| `validate_thesis(t)` | 운영 최소 검증, 위반 전부 나열 | `None` | `ThesisInvalid`, `AttributeError`(아래 2번) | `ops/journal.py` |
| `FieldChange` | `(path, old, new)` + `kind`, `render()` | — | — | 내부 |
| `flatten(obj, prefix="")` | dict/list → 점 경로 | `dict[str, Any]` | — | `diff_thesis` |
| `diff_thesis(old, new)` | 필드 단위 차이(경로 정렬) | `list[FieldChange]` | — | `ops/journal.py` |
| `render_diff(changes, *, old_label, new_label)` | 사람용 텍스트 + 핵심 필드 경고 | `str` | — | `ops/journal.py` |

`grep` 상 `src/msa/l3/pipeline.py`·`l3/schema.py` 에도 `validate_thesis` 라는 이름이 나오지만, 그것은 L3 쪽 동명 함수이고 이 모듈을 import 하지 않는다.

## 데이터 흐름

- 입력: 메모리의 thesis dict. 필수 최상위 필드는 `msa.thesis.load_spec()`(캐시됨)이 `docs/specs/thesis.schema.yaml` 의 `required` 에서 읽는다. 다른 I/O 는 없다.
- 변환: 필수 필드 존재(None·""·{}·[] 는 없음으로 본다), `triggers`·`invalidations`·`evidence` 비어 있지 않음, 항목별 필수 키와 enum, `cycle_confidence ∈ [0,1]`(bool 제외), `horizon_months` 정수 2개, `value_trap_axes` 5축 verdict, `gate_result.path` enum, contested/rejected 인데 `portfolio_eligible=true` 인 모순.
- 출력: 예외 또는 diff 텍스트. 부작용이 없다.

## 불변식·규칙

- §3: `evidence` 가 비면 거부한다. 각 증거에 `id, claim, source_url, date, reliability` 를 요구한다.
- §5: `invalidations` 가 비면 거부한다. 각 항목의 `action` 은 enum 안이어야 한다.
- 스펙 단일 출처: 필수 최상위 목록을 손으로 베끼지 않고 스펙 파일에서 읽는다(`test_ops_required_fields_come_from_the_spec_file`).
- docs/05 §6 논지 표류: 핵심 필드(`claim/mechanism/triggers/invalidations/cycle_confidence/horizon_months`)가 바뀌면 경고 줄을 붙인다.

## 심층 리뷰

1. **개선 · VERIFIED** — `flatten` 은 빈 dict·빈 list 를 아무 키도 남기지 않고 지운다. `{"x": {}}` 와 `x` 가 아예 없는 경우가 같은 평탄화 결과가 되어 diff 에서 "필드가 생겼다/사라졌다" 를 놓친다. 스냅샷은 `validate_thesis` 를 통과한 것이라 핵심 목록이 빈 경우는 없지만, `key_uncertainties: []` → 필드 삭제 같은 변화는 보이지 않는다.
2. **버그 의심 · VERIFIED** — 항목 타입을 확인하지 않는다. `for item in _nonempty_list(t, "triggers", errors): for k in (...): if not item.get(k)` 는 항목이 dict 라고 가정한다. 손으로 쓴 thesis 에 `triggers: ["유가 반등"]` 처럼 문자열 목록이 오면 `AttributeError` 가 나고, "모든 위반을 한 번에 보고" 하는 `ThesisInvalid` 경로를 벗어난다. `msa journal new --from` 에서 사람에게 트레이스백이 보인다. `value_trap_axes` 는 같은 문제를 이미 고쳤다(`isinstance(axes.get(a), dict)`, 테스트 `test_non_mapping_axis_value_is_a_validation_error_not_attributeerror`).
3. **개선 · VERIFIED** — `render_diff` 의 경고 문구는 핵심 필드를 다섯 개(`claim/mechanism/triggers/invalidations/cycle_confidence`)로 적지만 `_DRIFT_FIELDS` 에는 `horizon_months` 까지 여섯 개다. horizon 만 바뀌어도 경고가 뜨는데 문구에는 그 이름이 없다.
4. **개선 · VERIFIED** — `flatten` 의 리스트 인덱스 경로는 항목 하나를 앞에 끼워 넣으면 그 뒤 전부를 "변경" 으로 찍는다. docstring 은 "순서 변경도 표류다" 라고 의도를 밝히지만, 무효화 조건 하나 추가가 수십 줄 diff 가 되어 진짜 변경이 묻힐 수 있다. 사람의 판독 비용 문제다.
5. **좋은 점 · VERIFIED** — 위반을 모아 한 번에 보고한다. `cycle_confidence` 검사가 `bool` 을 숫자로 받지 않는다(`isinstance(c, int|float) or isinstance(c, bool)` 배제).
6. **좋은 점 · VERIFIED** — L3 검증기와 합치지 않은 이유(예외 계층과 종료코드 의미의 차이)를 docstring 이 밝히고, 갈라질 위험이 가장 큰 필수 필드 목록만은 스펙에서 함께 읽는다.

## 테스트

- `tests/test_ops_journal.py` — 빈 evidence·invalidations 거부, 스펙에서 온 필수 필드, 축 값 타입, 점검 항목의 thesis diff 기록.
- `tests/test_thesis.py` 는 `msa.thesis`(다른 모듈)를 다룬다.
- 빈 곳: (1) 트리거·무효화·증거 항목이 dict 가 아닐 때. (2) `flatten` 의 빈 컨테이너 소실. (3) `render_diff` 의 핵심 필드 경고가 `horizon_months` 변경에서도 뜨는지.
