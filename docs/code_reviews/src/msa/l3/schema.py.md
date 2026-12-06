# src/msa/l3/schema.py

thesis 객체를 `docs/specs/thesis.schema.yaml` 과 `docs/05-agent-research.md` §4 규약으로 검증하는 손으로 쓴 검증기다. 오류(`errors`)는 저장 거부 사유이고 경고(`warnings`)는 리포트 표시용이다. required 목록과 enum 은 스펙 파일(`msa.thesis.load_spec()`)에서 읽는다.
L3 파이프라인의 마지막 관문이다(`pipeline.run_research` 가 `validate_thesis` → 실패면 `ThesisRejected`, exit 2). 저장된 `cycle_confidence`·`gate_result` 를 `gates` 함수로 다시 돌려 대조하는 재도출 검사도 여기 있다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `CORRELATION_PHRASES`·`UNOBSERVABLE_PHRASES` | 금지 어구 튜플 | 상수 | — | `_check_claim`, `_check_observables`, 테스트 |
| `CLAIM_MAX_LEN`·`EVIDENCE_STALE_MONTHS` | `400`·`12` | 상수 | — | 검사 |
| `NAME_CHECKED_FIELDS` | 종목명 검사 필드 5개 | 상수 | — | `_check_claim` |
| `CONFIDENCE_RECOMPUTE_TOL` | `1e-6`(검증 도구의 수치 여유) | 상수 | — | `_check_recompute` |
| `EVIDENCE_DATE_FORMATS` | `("%Y-%m-%d", "%Y-%m", "%Y")` | 상수 | — | `_evidence_date` |
| `ACTIONS`·`JUDGED` | `msa.thesis` 재수출(옛 이름) | 상수 | — | 옛 임포트 |
| `ValidationResult` | `(errors, warnings)` + `ok`·`error()`·`warn()` | — | — | `pipeline` |
| `ThesisRejected` | `Rejected, ValueError` (exit 2), `.result` | 예외 | — | `pipeline`(`_check_referee_shape`·`run_research`), `cli.research`(959행), `pipeline/run.py`(919행) |
| `opt_str_or_none` | `(v)` | `str \| None` | — | 내부 |
| `validate_thesis` | `(thesis, *, asof=None, member_tickers=(), member_names=(), bear_case_original=None, spec=None)` | `ValidationResult` | — (스펙 로드 실패는 그대로) | `pipeline.run_research`(733행, `asof=gen`) |

`ops/thesis.py` 에도 같은 이름의 `validate_thesis` 가 있지만 별개 함수다(운영 계층의 얕은 검사, `ThesisInvalid`). `msa journal` 은 그쪽을 쓴다.

## 데이터 흐름

**입력**: thesis dict, 판정일 문자열(`asof` 인자 — 파이프라인은 `generated_at` 날짜 `gen` 을 넘긴다), 구성원 티커·영문명, bear 원문, 스펙(기본 `load_spec()` → `docs/specs/thesis.schema.yaml`).

**변환** (순서)
1. `_check_required` — 스펙 required 가 없거나 `None` 이면 여기서 반환.
2. `_check_claim` — `horizon_months` 정수 2개·오름차순, claim 비었음/400자 초과, 5개 서술 필드의 구성원 티커(단어 경계)·영문명(4자 이상) 등장 → 경고, mechanism 비었음/상관 어구 → 오류.
3. `_check_evidence` — 비었으면 `R_EVIDENCE_EMPTY`. 항목별 필드 5개, id 중복, reliability enum, `internal://` 자기 출처 거부, URL 형식 경고, 날짜 파싱 → 판정일 이후 `R_EVIDENCE_FUTURE`(오류) / 12개월 초과 경고 / `YYYY-MM-01` 자리표시자 경고.
4. `_check_observables` ×2 — triggers(필드·status enum·관측 불가 어구), invalidations(비면 거부·필드·action enum·관측 불가 어구).
5. bear_case 비었음·원문 불일치.
6. `_check_axes` — 5축 존재, verdict enum, refs 배열·매달림, 판정(cycle/warning/death)이면 refs 필수 + medium 이상 1개. `_check_unit_demand` — 축1 available·source·contested 일관성과 `axis1_contested == (pre != post or sign_split)` 파생 대조.
7. `_check_gate` — status enum, contested/rejected 면 편입 불가, contested 면 ruling·refs, rejected 면 path enum, 5축 스냅샷.
8. `cycle_confidence` 범위(bool 제외).
9. `_check_recompute` — 스냅샷 = 본문, 확신도·게이트를 `gates` 로 재도출. thesis 에 없는 L1 입력(`capex_to_da_qtrs_below1`·`small_sample`·`short_hist`·`cycle_class`)은 경고하고, 그 입력이 낼 수 있는 값을 **전부 열거해** 저장값이 그중 하나인지 본다.
10. `key_uncertainties` 비었으면 경고.

**출력**: `ValidationResult`. 파일·DB·네트워크·환경변수를 쓰지 않는다.

**오류·종료 코드**: 이 함수는 던지지 않는다. 호출자가 `ok` 가 거짓이면 `ThesisRejected`(exit 2)를 던진다.

## 불변식·규칙

- **§3**: 증거가 비면 거부, `internal://` 자기 출처 거부(2026-08-25 실측), 판정한 축은 refs 필수 + low 만으로는 판정 불가. 다만 출처가 claim 을 **담는지**는 보지 않는다 — 그것은 `evidence_audit` 의 몫이다.
- **§4**: 종목명 등장은 경고(§4 가 정한 등급 그대로)이고, 검사 필드를 claim 밖 서술 필드 전체로 넓혔다.
- **§5**: invalidations 가 비면 `R_INVALIDATIONS_EMPTY`, action 이 enum 밖이면 거부.
- **§1**: 재도출 대조로 "손으로 쓴 숫자" 를 거부한다. 모르는 입력은 필수로 발명하지 않고 열거한다. 금지 어구 목록·400자·12개월은 선언값이고, 이 리뷰는 그 값의 조정을 제안하지 않는다.
- **§2**: 재도출 입력이 없다는 사실을 `W_*_INPUT_ABSENT` 로 매번 적는다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 월·연 단위 날짜가 미래 증거 검사와 자리표시자 경고를 함께 피한다.** `EVIDENCE_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m", "%Y")` 라 `"2026-08"` 은 2026-08-01, `"2026"` 은 2026-01-01 로 읽힌다. 판정일이 2026-08-20 이고 실제 발행일이 8월 25일인 문서를 `"2026-08"` 로 적으면 `d > today` 가 거짓이라 `R_EVIDENCE_FUTURE` 를 통과한다. 자리표시자 경고는 원문 문자열에 `re.match(r"^\d{4}-\d{2}-01$", raw.strip())` 을 쓰므로 `"2026-08"`·`"2026"` 에는 걸리지 않는다. 바로 위 주석이 "월초·연초 반올림은 미래 증거 검사를 구조적으로 우회한다" 라고 적은 바로 그 우회가 더 짧은 표기로는 경고 없이 열려 있다. 최소한 일 단위가 아닌 형식으로 읽힌 날짜에도 같은 경고를 붙이거나, 미래 판정을 "그 기간의 마지막 날" 기준으로 해야 규칙의 의도와 맞는다. 프롬프트(`roles.EVIDENCE_ITEM_SCHEMA`)는 `YYYY-MM-DD` 만 요구한다.
2. **[위험 · VERIFIED] 판정일 문자열이 잘못되면 조용히 오늘로 바뀐다.** `today = _evidence_date(asof) or date.today()` 는 `asof` 가 `None` 일 때뿐 아니라 파싱에 실패할 때도 오늘을 쓴다. 파이프라인은 `generated_at` 에서 뽑은 날짜를 넘기므로 지금 경로에서는 일어나지 않지만, 재검증 용도로 다른 호출자가 형식이 틀린 값을 주면 미래 증거 기준이 경고 없이 바뀐다(§2). `R_EVIDENCE_FUTURE` 의 메시지도 "asof {today} 이후다" 라고 적는데, 이 값은 데이터 `asof` 가 아니라 판정일이다(docs/05 §6.9 의 두 날짜 분리와 용어가 어긋난다).
3. **[위험 · VERIFIED] 금지 어구가 부분 문자열로 걸려 정당한 문장도 저장 거부된다.** `_contains_any` 는 소문자 `in` 검사다. invalidation 의 observable 에 "정부가 보조금 대상을 재평가해 축소 발표" 처럼 **관측 가능한 정책 사건**을 적어도 `"재평가"` 때문에 `R_TRIGGER_NOT_OBSERVABLE`(오류)가 된다. mechanism 에 "correlation" 을 부정문으로 써도("상관이 아니라 공급 차질이 원인") `"correlat"`·`"상관"` 류에 걸린다. 결과는 exit 2 이고 라운드 전체가 버려진다. 목록은 docs/05 §4 의 선언이므로 값을 바꾸자는 것이 아니라, 오류 메시지가 걸린 어구를 보여 주므로 사람이 재실행 비용을 알고 쓰도록 리포트에 이 성격(부분 일치)을 밝혀 두는 정도가 맞다.
4. **[위험 · VERIFIED] 축2·축4 의 `death` 를 거르지 않는다.** `_check_axes` 는 `v not in AXIS_VERDICTS` 만 본다. referee 프롬프트가 금지한 capital_cycle·cost_curve 의 death 가 그대로 저장되고, `gates` 는 그 값을 반영하지 않는다(gates 리뷰 관찰 2, roles 리뷰 관찰 2). 마지막 관문인 이 모듈에서 오류나 경고 하나로 닫을 수 있다.
5. **[개선 · VERIFIED] 정수가 아닌 evidence id 는 항목 오류가 나지 않는다.** `if "id" in e and isinstance(e["id"], int):` 를 통과하지 못한 `"3"` 같은 문자열 id 는 `R_EVIDENCE_FIELD`(존재·공백만 봄)도 통과하고 `ev_ids` 에만 빠진다. 그 증거를 가리키는 축은 `R_AXIS_REFS_DANGLING` 으로 거부되므로 결국 막히지만, 오류 메시지가 원인(id 형식)이 아니라 결과(매달린 참조)를 가리킨다. 반대로 `True` 는 `int` 하위형이라 id 1 로 들어간다(범위 검사가 bool 을 거른 것과 대조된다).
6. **[개선 · VERIFIED] `R_AXIS1_CONTESTED_DERIVED` 의 파생식이 L1 과 같지 않다.** `derived = pre != post or bool(ud.get("sign_split"))` 는 스펙 note 그대로지만, L1(`l1/blocks.py`)은 한쪽이 `"n/a"` 이면 contested 로 치지 않는다. `contracts.Axis1Inputs.contested` 도 이 모듈과 같은 식이라 파일 안에서는 일관되지만, L1 이 `axis1_contested=false` 로 낸 thesis 를 `pre="n/a"`·`post="cycle"` 그대로 실으면 이 검사가 거부할 수 있다(contracts 리뷰 관찰 1 과 같은 사안, 발생 빈도는 확인하지 않았다).
7. **[좋은 점 · VERIFIED] 재도출 대조가 모르는 입력을 발명하지 않는다.** docstring 의 표대로 L1 입력이 없으면 경고하고 가능한 값을 전부 열거해 대조한다. "없다고 거부하면 선언되지 않은 필수 필드를 발명하는 것" 이라는 §1 판단과 "조용히 넘기지 않는다" 는 §2 판단을 둘 다 지킨다. 허용오차 1e-6 의 근거(가장 작은 항 0.05 보다 4자리 작음)도 적혀 있다.
8. **[좋은 점 · VERIFIED] bool 을 숫자에서 뺐다.** `cycle_confidence: true` 가 1.0 으로 통과하고 재도출이 조용히 건너뛰는 경로를 주석과 함께 막았다(`isinstance(c, bool)`).
9. **[좋은 점 · VERIFIED] 자리표시자 경고를 오래됨 검사와 분리했다.** 같은 `elif` 사슬에 두면 하나가 다른 하나를 가린다는 이유와 실측(309건 중 70건)이 주석에 있다. 관찰 1 은 이 검사의 범위 밖 표기에 관한 것이다.

## 테스트

- `tests/test_l3_schema.py`(34개): required, evidence 비었음·필드·중복·reliability·자기 출처·미래·오래됨·자리표시자, invalidations 비었음·action, 상관 어구, 관측 불가 어구, 종목명 경고(필드 확장), horizon, bear 원문, 축 refs·low 등급, 축1 일관성·파생, 게이트 enum·contested·path·스냅샷, 확신도·게이트 재도출(입력 없음 열거 포함), bool 확신도.
- `tests/test_l3_pipeline.py`(`ThesisRejected` 경로), `tests/test_pipeline_run.py`(월간 루프의 거부 처리).
- **빈틈**: `"2026-08"`·`"2026"` 날짜의 미래 판정(관찰 1), 잘못된 `asof` 문자열(관찰 2), 축2·축4 death(관찰 4), 문자열·bool id(관찰 5).
