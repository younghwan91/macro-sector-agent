# src/msa/l3/pipeline.py

`msa research <theme>` 의 오케스트레이션이다. supply·catalyst·bear 세 역할을 병렬로(bear 는 점수 없는 입력으로) 부르고, 증거를 전역 번호로 합친 뒤 referee 를 부른다. 그 다음 `gates` 로 확신도·게이트를 기계 적용하고 `schema.validate_thesis` 를 통과한 thesis 만 `state/theses/<asof>/` 에 쓴다.
L3 의 진입점이다. 호출자는 `cli.research`·`pipeline/run.py`(월간)·`pipeline/daily.py`(일간 미판별 테마)이고, 산출물은 `msa ops ingest-theses`·`msa portfolio-inputs`·`msa check` 가 읽는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `EVIDENCE_ROLE_ORDER` | `("supply_analyst","catalyst_analyst","bear")` | 상수 | — | `merge_evidence` |
| `RoleOutputs` | `(supply, catalyst, bear, referee)` | — | — | `ResearchResult` |
| `ResearchResult` | 결과 묶음(thesis·validation·gate·confidence·diff·contested·ledger·report_md·roles·warnings·경로·decision_date) | — | — | `cli.py`, `pipeline/run.py`, `pipeline/daily.py` |
| `merge_evidence` | `(outputs)` | `(전역 증거, role→{local:global})` | `KeyError`·`ValueError`(id 형식) | `run_roles` |
| `REF_KEYS` | `("evidence_refs","referee_evidence_refs")` | 상수 | — | `_remap_refs` |
| `DATA_LAG_WARN_DAYS` | `7` | 상수 | — | `run_research` |
| `run_roles` | `(inputs, provider, ledger)` | `(RoleOutputs, merged)` | 제공자 예외 · `RoleOutputError` | `run_research` |
| `build_thesis` | `(inputs, roles, evidence, *, generated_at)` | `(thesis, GateResult, ConfidenceResult)` | `ThesisRejected`(referee 모양) · `ValueError`(enum 밖 판정) | `run_research` |
| `count_contested` | `(theses_root, asof, current_theme, current_status)` | `ContestedCount` | — | `run_research`, `tests/test_l3_pipeline.py` |
| `render_report` | `(inputs, thesis, gate, conf, val, diff, cc, ledger, provider_name)` | `str` | — | `run_research` |
| `write_outputs` | `(theses_root, inputs, res)` | `(out_dir, thesis_path)` | I/O | `run_research` |
| `run_research` | `(inputs, provider, *, theses_root, write=True, generated_at=None)` | `ResearchResult` | `ValueError`(판정일 < 스냅샷일) · `ThesisRejected` · `ProviderError` | `cli.research`, `pipeline/run.py`, `pipeline/daily.py`, 테스트 |

(`pipeline/assemble.py` 의 `build_thesis` 는 같은 이름의 다른 함수다.)

## 데이터 흐름

**입력**: `ResearchInputs`(`contracts.assemble_inputs`), `LLMProvider`, `theses_root`(`state/theses`). 기존 라운드 파일(`state/theses/<asof>/*.thesis.yaml`, 직전 라운드 디렉터리)을 contested 집계에 읽는다.

**변환**
1. `run_research` 가 판정일 `gen = generated_at or inputs.decision_date or inputs.asof` 을 정하고 `gen < asof` 면 거부, `gen − asof > 7일` 이면 지연 문구를 만든다.
2. `run_roles`: `ThreadPoolExecutor(3)` 로 supply·catalyst(스코어카드 포함)·bear(`inputs.bear_view()`)를 부르고 각 결과를 `ledger.record` → `res.json()` → `check_role_output` 으로 얕게 검사한다.
3. `merge_evidence` 가 역할 순서대로 증거를 1..N 으로 다시 번호 매기고 `role` 표지를 붙인다. `_remap_ids` 가 각 산출의 `evidence_ids` 를 전역 번호로 바꾼다.
4. referee 는 통합 증거와 `next_evidence_id = N+1` 을 받는다. referee 가 추가한 증거 id 가 기존 번호와 겹치면 `max(known)+1` 로 밀고 `_remap_refs` 로 referee 자신의 참조도 고친다.
5. `build_thesis`: `_check_referee_shape`(중첩 키) → `_unit_demand_axis`(L1 축1 값을 그대로 옮기고, 가용하면 스캔 자체를 `reliability: medium` 증거로 추가) → `_judge`(확신도·게이트) → thesis dict 조립. `bear_case` 는 bear 원문, triggers·invalidations 에 `status: pending`, `inputs` 블록에 `data_asof`·`decision_date`·`data_lag_days` 셋을 남긴다.
6. `validate_thesis(thesis, asof=gen, …, bear_case_original=…)` — 오류가 있으면 `ThesisRejected`(저장 안 함).
7. `thesis_diff`(이전 thesis 대비 표류), `count_contested`(이번 라운드 contested 수 + 직전 라운드에서 넘어온 미해소 수), `render_report`.
8. `write_outputs`: `<theme>.thesis.yaml` 을 쓰고, `dir_lock(out_dir)` 안에서 `<theme>.report.md`·`contested.json` 을 쓰며, `rejected` 면 `rejections-pending.yaml` 의 그 테마 행을 갈아 끼운다.

**출력 파일**: `state/theses/<asof>/<theme>.thesis.yaml`(`docs/specs/thesis.schema.yaml` 형식 + `cycle_confidence_terms`·`cycle_confidence_by`·`inputs`), `<theme>.report.md`, `contested.json`(`asof, round_contested, round_themes, carried_over, carried_over_themes`), `rejections-pending.yaml`(`gates.rejection_row` 행 목록).

**오류·종료 코드**
- `ThesisRejected`(exit 2): 스키마 미달·referee 모양 미달 — 저장하지 않는다. CLI 가 오류 목록을 찍고 2 로 끝난다.
- `ProviderError`(exit 3): 제공자 실패.
- `ValueError`(판정일 < 스냅샷일, enum 밖 판정), `RoleOutputError`(`ValueError`): `MsaError` 가 아니라 트레이스백으로 끝난다(관찰 3).
- 게이트 기각은 **저장한다**(종료 코드 0, `rejections-pending.yaml` 에 행).

## 불변식·규칙

- **§3**: 증거 없는 thesis 는 `validate_thesis` 가 거부한다. referee 가 증거 번호를 다른 역할의 것으로 잘못 가리키지 않게 충돌 id 를 재배정한다.
- **§4**: 종목을 만들지 않는다. bear 는 `BearInputs`(점수·순위 없음)만 받는다. 리포트 끝에 "종목은 L4 가 고른다" 를 적는다.
- **§5**: invalidations 가 비면 `validate_thesis` 가 거부하고 저장되지 않는다.
- **docs/05 §4**: 스키마 미달은 저장 거부, 게이트 기각은 저장. `bear_case` 는 원문 그대로 싣고 `R_BEAR_CASE_NOT_VERBATIM` 으로 대조한다.
- **docs/05 §6.9**: 증거의 미래 여부는 판정일로 잰다(`validate_thesis(asof=gen)`). 라운드 디렉터리는 스캔 날짜(`inputs.asof`)로 묶는다.
- **§8**: 산출은 파일뿐이다. 리포트가 "투자 조언이 아니며 집행은 사람이 한다" 를 적는다.
- `DATA_LAG_WARN_DAYS = 7` 은 판정을 막지 않는 표시 기준이다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 데이터 지연 경고가 리포트와 thesis 어디에도 실리지 않는다.** `stale_note` 는 `warnings=stale_note + list(inputs.warnings) + list(val.warnings)` 로 `ResearchResult.warnings` 에만 들어간다. `render_report` 는 `inputs.warnings` 만 찍고, thesis 의 `inputs.warnings` 도 `list(inputs.warnings)` 다. `cli.research` 는 `res.report_md` 만 출력하고 `pipeline/run.py` 도 `res.warnings` 를 기록하지 않는다. `DATA_LAG_WARN_DAYS` 주석("리포트·thesis 에 경고로 남긴다")과 테스트 이름(`test_stale_snapshot_is_reported_not_hidden` — 실제로는 `res.warnings` 만 본다)이 약속하는 것이 산출물에 없다. thesis 에는 숫자 `data_lag_days` 만 남는다. 스토어가 2026-09-10 에 멈춰 있는 지금은 모든 판정이 이 경우다.
2. **[버그 의심 · VERIFIED] 같은 라운드 재실행에서 기각이 풀려도 기각 행이 남는다.** `_write_round_files` 는 `if res.gate.status == "rejected":` 일 때만 `rejections-pending.yaml` 을 읽고 그 테마 행을 지운 뒤 새 행을 넣는다. 첫 실행이 `rejected`, 재실행이 `passed` 면 파일을 건드리지 않으므로 낡은 기각 행이 남는다. 그 사이 `<theme>.thesis.yaml` 은 `passed` 로 덮어써져, 같은 디렉터리의 두 파일이 서로 다른 판정을 말한다. 기각이 아닐 때도 그 테마 행을 지워야 한다(`docs/05` §7.1 은 이 파일을 "연구 시점 기록" 으로 둔다).
3. **[위험 · VERIFIED] 몇몇 입력 거부가 정해진 종료 코드 대신 트레이스백으로 끝난다.** (a) `if gen < inputs.asof: raise ValueError(...)` — 입력 거부인데 `RefusedInput`(exit 1)이 아니다. (b) `check_role_output` 의 `RoleOutputError(ValueError)` — 역할 산출 계약 위반인데 exit 2 가 아니다. (c) `_judge` 의 `AxisVerdicts(...)` — referee 가 enum 밖 문자열을 내면 `ValueError`. `_check_referee_shape` 는 `"verdict" not in axes[a]` 로 **키의 존재**만 본다. `ClaudeCodeProvider` 는 enum 을 강제하지 않으므로 (c) 는 기본 경로에서 실제로 열려 있다. `cli_guard` 의 원칙("트레이스백은 버그에만")과 docs/05 의 1/2/3 규약에 맞추려면 (a) 는 `RefusedInput`, (b)·(c) 는 `ThesisRejected` 로 올려야 한다. `pipeline/run.py` 에서도 이 셋은 `rejected_schema` 가 아니라 `failed` 로 분류된다.
4. **[위험 · VERIFIED] 모르는 로컬 증거 번호가 다른 역할의 전역 번호로 바뀌지 않고 그대로 남는다.** `_remap_ids` 는 `[m.get(int(x), int(x)) for x in v]` 라, bear 가 증거 2건을 내고 `evidence_ids: [7]` 을 쓰면 7 이 그대로 남는다. 전역 7 은 catalyst 의 증거일 수 있고, referee 프롬프트는 bear 의 공격이 catalyst 의 증거에 기대는 것처럼 보게 된다. `merge_evidence` 도 한 역할 안의 중복 로컬 id 를 `remap[role][int(e["id"])] = g` 로 덮어써 먼저 온 증거가 참조를 잃는다. 둘 다 저장되는 thesis 의 축 참조에는 직접 닿지 않지만(referee 가 전역 목록을 보고 새로 고른다) referee 의 대조 재료를 오염시킨다. 매핑에 없는 id 는 버리고 그 수를 경고로 남기는 편이 §2 에 맞다.
5. **[위험 · SUSPECTED] 구독 경로에서도 리포트에 달러 추정 비용이 찍힌다.** `render_report` 는 `ledger.estimated_usd()` 를 "추정 비용: $x" 로 적는다. `ClaudeCodeProvider` 가 돌려준 모델 이름이 `PRICE_PER_MTOK` 키(`claude-sonnet-5`)와 같으면 값이 나오는데, 그 경로는 크레딧 0 이다. 게다가 `_Envelope` 가 캐시 읽기 토큰을 입력 토큰에 합쳐 정가로 곱해진다. 명목 비용(`notional_usd`)은 리포트에 없다. 모델 키가 실제로 일치하는지는 CLI 출력을 확인하지 못했다.
6. **[개선 · VERIFIED] 증거 표의 "12개월 초과" 표시는 경고 문자열을 되파싱한다.** `w.split("]")[0].split("[")[-1]` 은 `schema._check_evidence` 의 메시지 형식(`evidence[{id}]`)에 기댄다. 메시지 문구가 바뀌면 표시가 조용히 사라진다. `ValidationResult` 에 구조화된 id 목록을 두는 편이 안전하다.
7. **[좋은 점 · VERIFIED] referee 증거 충돌을 재배정하고 참조까지 고친다.** 주석이 이유를 정확히 적는다 — 고치지 않으면 축 판정이 남의 증거를 가리키고, 그 번호가 실재하므로 스키마도 통과한다.
8. **[좋은 점 · VERIFIED] referee 산출의 중첩 모양을 저장 전에 거부한다.** `_check_referee_shape` 가 없던 시절에는 `KeyError` 트레이스백이 났다. 지금은 `ThesisRejected`(exit 2)로 들어온다(관찰 3 의 enum 값 검사만 남았다).
9. **[좋은 점 · VERIFIED] 두 날짜를 모두 남긴다.** thesis `inputs` 에 `data_asof`·`decision_date`·`data_lag_days` 가 함께 있어, 나중에 어느 기준으로 증거의 미래 여부를 쟀는지 복원할 수 있다.

## 테스트

- `tests/test_l3_pipeline.py`(40개): mock 전체 실행·산출 파일, 확신도 기계 적용, bear 원문·점수 은닉·`BearInputs` 계약, 하드 기각 저장 + pending 행, 사망 상한, 스키마 실패 비저장(상관 서술 포함), 축1 적용 불가 흐름, contested 기각/보류·집계·이월 해소, thesis diff, 비용 장부·검색 예산, Anthropic 요청 조립, fixture 전체 실행, CLI dry-run·fixture·exit 2·exit 1, 같은 라운드 재실행 prior, 판정일 기준 미래 증거·판정일 < 스냅샷 거부·두 날짜 기록·지연 경고, 생존 플래그, 출처 표기, 라이브 대시보드 인용 금지.
- `tests/test_l3_claude_code.py`·`tests/test_pipeline_daily.py`·`tests/test_pipeline_run.py` 가 다른 경로로 부른다.
- **빈틈**: 지연 경고가 `report_md` 에 있는지(관찰 1), 기각→통과 재실행 후 `rejections-pending.yaml`(관찰 2), enum 밖 판정의 종료 코드(관찰 3), 모르는 로컬 id(관찰 4)를 재는 테스트가 없다.
