# src/msa/l3/contracts.py

L3 가 받는 입력의 타입 계약과 로더다. L1 스캔 파일(`state/scans/<date>/scoreboard.csv`·`indicators.csv`), DuckDB 구성원 PIT 재무, 이전 thesis, `docs/cases/*.md` few-shot 을 묶어 `ResearchInputs` 하나로 만든다.
bear 격리 계약(`BearInputs`)과 축 1 의 L1 값(`Axis1Inputs`)이 여기 있다. 파이프라인상 L1 산출물과 L3 역할 프롬프트 사이의 경계 파일이며, L4·L5 를 임포트하지 않는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `SCORE_BLOCKS` | `("A".."F")` | 상수 | — | `load_scorecard` |
| `L1_SCORE_FIELDS` | bear 프롬프트 금지 토큰 14개 | 상수 | — | `l2/analyst.py`, `tests/test_l3_pipeline.py` |
| `InputsError` | `RefusedInput, RuntimeError` | 예외(exit 1) | — | `cli.research`, `pipeline/run.py`, `pipeline/daily.py` |
| `Axis1Inputs` | frozen dataclass 12필드 + `available`·`unit_series_source`·`contested`·`verdict` 속성 | — | — | `l3/gates`, `l3/schema`, `l3/pipeline`, `tests/_l3_synth.py` |
| `ThemeScorecard` | frozen dataclass + `summary_for_prompt()` | `dict` | — | `l3/roles._fmt_scorecard`, `tests/_l3_synth.py` |
| `MemberSummary` | frozen dataclass 8필드 | — | — | `l3/roles._fmt_members` |
| `CaseStudy` | `(case_id, text)` | — | — | `l3/roles._fmt_cases` |
| `ResearchInputs` | frozen dataclass + `member_tickers`·`bear_view()` | `BearInputs` | — | `l3/roles`, `l3/pipeline`, `tests/_l3_synth.py` |
| `BearInputs` | 점수 없는 부분집합 | — | — | `l3/roles.bear_request` |
| `latest_scan_dir` | `(scans_root, asof=None)` | `Path` | `InputsError` | `assemble_inputs`, `pipeline/daily.py`, `l1/scan.py` |
| `load_scorecard` | `(scan_dir, theme_id)` | `ThemeScorecard` | `InputsError` | `assemble_inputs`, `tests/_l3_synth.py` |
| `find_prior_thesis` | `(theses_root, theme_id, asof)` | `Path \| None` | — | `assemble_inputs`, `pipeline/run.py` |
| `load_prior_thesis` | `(path)` | `dict \| None` | yaml 오류는 그대로 | `assemble_inputs` |
| `CASE_STUDY_SKIP` | `{"README.md"}` | 상수 | — | `load_case_studies` |
| `load_case_studies` | `(cases_dir)` | `tuple[CaseStudy,...]` | — | `assemble_inputs`, `tests/test_l3_pipeline.py` |
| `members_from_store` | `(store, theme_id, themes, asof, top_n=12)` | `list[MemberSummary]` | `InputsError`(구성원 0명) | `assemble_inputs`, `tests/test_l3_data.py` |
| `assemble_inputs` | `(theme_id, *, state_dir, asof=None, decision_date=None, cases_dir=None, with_store=True, top_members=12)` | `ResearchInputs` | `InputsError`, `KeyError`(모르는 테마) | `cli.research`, `pipeline/run.py`, `pipeline/daily.py`, `tests/test_l3_pipeline.py` |

## 데이터 흐름

**입력**
- 파일: `state/scans/<date>/scoreboard.csv`·`indicators.csv`(index = theme), `state/theses/<date>/<theme>.thesis.yaml`, `docs/cases/*.md`(`Paths.case_studies`), `state/themes.yaml`(`load_themes`).
- DuckDB: `Paths.duckdb`(`MSA_DUCKDB`, 읽기 전용). `membership_from_store` → 구성원, `store.latest_mcap(tickers, asof)` → 시총, `first_reported_quarterly_sql`·`ttm_window_sql`(`msa.data.pit`) → 분기 재무.
- 환경: `MSA_STATE` 는 호출자가 `state_dir` 로 넘긴다. `decision_date` 기본은 `date.today()`.

**변환**
1. `latest_scan_dir` 가 `scan_dirs(scans_root)` 중 `scoreboard.csv` 가 있고 이름이 `asof` 이하인 마지막 디렉터리를 고른다.
2. `load_scorecard` 가 두 CSV 에서 테마 행을 꺼내 `Axis1Inputs`(L1 텍스트·수치 그대로)와 `ThemeScorecard` 를 만든다. `short_hist` 는 `short_hist_D/roic/margin/range` 중 하나라도 참이거나 스코어보드 `short_hist` 가 참이면 참이다.
3. `members_from_store` 가 `datekey <= asof` 최초 보고 분기 → 4분기 TTM(400일 창) → 마지막 분기가 `asof − 15개월` 이후인 종목만 → 시총 내림차순 `top_n` 행으로 revenue_ttm·capex/D&A·순부채/EBITDA·EBITDA 마진·유동부채/시총을 낸다.
4. `find_prior_thesis` 가 `<date ≤ asof>/<theme>.thesis.yaml` 중 최신(같은 라운드 포함)을 찾는다.
5. `assemble_inputs` 가 위를 묶고, 스토어 없음·`--no-store`·few-shot 없음을 `warnings` 에 적는다. `prior_thesis_path` 는 `state_dir` 상대 경로, `scan_dir` 은 `state/scans/<name>` 라벨이다.

**출력**: `ResearchInputs`(파일을 쓰지 않는다).

**오류 경로**: `InputsError`(exit 1) — 스캔 디렉터리·스캔 없음, 테마가 스코어보드·indicators 에 없음, 구성원 0명. `ThemeSet.get` 의 `KeyError` 는 `MsaError` 가 아니어서 CLI 에서 트레이스백으로 끝난다(테스트 `test_cli_research_unknown_theme_exit_1` 은 종료 코드 1 만 본다).

## 불변식·규칙

- **§4 + docs/05 §6**: `BearInputs` 에 점수·순위·블록·축1 판정 필드가 **없다**. 타입 자체가 격리 계약이고, `L1_SCORE_FIELDS` 는 프롬프트 본문 전수 검사 목록이다.
- **§2**: 스토어 없음·few-shot 없음은 `warnings` 로 리포트까지 간다. 구성원 0명이면 예외다.
- **PIT 규약**: 구성원 재무는 `datekey <= asof` 최초 보고 분기만 쓴다(`first_reported_quarterly_sql`). 오늘의 스캔 경로이며 스냅샷 지표(유동부채/시총)도 같은 질의로 나온다.
- **docs/05 §6.9**: `asof`(스냅샷)와 `decision_date`(판정일)를 분리해 들고 다닌다.
- 임계: `top_n=12`, TTM 400일, 최근성 15개월은 PIT 규약에서 온 질의 상수다. 조정 대상으로 보지 않는다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] `Axis1Inputs.contested` 가 L1 의 contested 정의와 다르다.** L1(`l1/blocks.py`)은 `contested = ((post != pre) & (post != "n/a") & (pre != "n/a")) | split` 로 `n/a` 를 제외한다. 여기 `contested` 는 `return bool(self.verdict_pre_ss != self.verdict_post_ss) or bool(self.sign_split)` 이라, post 가 판정을 냈고 pre 가 `"n/a"`(또는 결측 `None`)이면 **L1 은 contested 가 아니라고 했는데 L3 는 contested 로 본다.** 그러면 게이트 1단이 발동해 referee 서술이 없으면 `rejected` 로 닫힌다. indicators.csv 의 `axis1_contested` 열은 읽지 않는다. 클래스 docstring 의 "L3 는 이것을 다시 판정하지 않는다" 와도 어긋난다. 실제로 pre 만 `n/a` 인 행이 생기는지는 데이터로 확인하지 못했다(발생 빈도는 SUSPECTED).
2. **[버그 의심 · VERIFIED] `--asof` 를 주면 `asof` 가 스캔 날짜가 아니게 된다.** `asof_s = asof or scan_dir.name` 이라, `--asof 2026-09-15` 에 최신 스캔이 `2026-09-10` 이면 `ResearchInputs.asof = "2026-09-15"` 다. 그런데 필드 주석은 "가격·재무 스냅샷의 마지막 날 (= 쓰는 스캔의 날짜)" 이다. 결과: 스코어카드는 09-10 스캔, 구성원 재무 PIT 상한은 09-15, thesis 의 `inputs.data_asof` 는 09-15, 산출 디렉터리 `state/theses/2026-09-15/` 는 스캔 라운드(`state/scans/2026-09-10/`)와 갈라진다. pipeline docstring 의 "`scan`·`research`·`picks` 가 같은 라운드를 공유" 가 깨진다. `asof_s = scan_dir.name` 이 계약에 맞다.
3. **[위험 · VERIFIED] 구성원 요약에서 빠진 종목을 세지 않는다.** `last` CTE 의 `calendardate >= date '{asof}' - interval 15 month` 와 `limit {int(top_n)}` 이 오래된 분기만 있는 구성원을 조용히 떨어뜨린다. 경고는 `if not out:`(0행)일 때만 난다. 구성원 30명 중 3명만 남아도 프롬프트에는 그 3행이 "시총 상위" 로 실린다. 제외 수를 `warnings` 에 적어야 §2("제외한 것은 세어서 돌려준다")에 맞다.
4. **[위험 · VERIFIED] SQL 에 `asof` 를 문자열로 끼운다.** `f" and f.datekey <= '{asof}' ..."` 와 `date '{asof}'` 는 형식 검증 없이 들어간다. CLI 인자에서 오는 로컬 도구라 보안 위험은 낮지만, `2026-9-1` 같은 값은 DuckDB 문자열 비교에서 의도와 다른 PIT 상한이 된다. 진입점에서 `date.fromisoformat` 으로 한 번 검증하면 닫힌다.
5. **[개선 · VERIFIED] 모듈 표와 실제 동작이 다르다.** 머리말 표는 구성원 재무 "없으면 경고 남기고 비운다" 라고 적지만, 스토어가 있고 구성원이 0명이면 `members_from_store` 가 `InputsError` 를 던진다. 동작은 §2 에 맞다. 표를 "스토어 없음 → 경고 · 구성원 0명 → 예외" 로 고쳐야 한다.
6. **[개선 · VERIFIED] 모르는 테마가 `KeyError` 트레이스백으로 끝난다.** `theme = themes.get(theme_id)` 의 `KeyError` 는 `InputsError` 로 바뀌지 않는다. 테마 확인을 `load_scorecard` 보다 먼저 하거나 감싸면 `cli_guard` 규약("트레이스백은 버그에만")에 맞는다.
7. **[좋은 점 · VERIFIED] bear 격리가 타입으로 되어 있다.** `bear_view()` 는 `scorecard` 를 넘기지 않고 `cycle_class` 만 옮긴다. `roles.bear_request(inputs: BearInputs)` 와 짝을 이뤄, 점수를 실수로 bear 에 실을 경로가 타입 검사에서 막힌다.
8. **[좋은 점 · VERIFIED] `find_prior_thesis` 의 `<=` 가 같은 라운드 재실행의 diff 를 복원한다.** docstring 이 왜 `<` 가 틀렸는지(supersedes null · 경로 덮어쓰기)와 왜 덮어쓰기를 막지 않는지(§6 은 `journal/` 규칙)를 함께 적었다.

## 테스트

- `tests/test_l3_pipeline.py`: `test_assemble_inputs_from_scan_files`, `test_assemble_inputs_loads_prior_and_cases`, `test_default_few_shot_source_is_the_committed_case_library`, `test_missing_scan_dir_raises`, `test_bear_view_contract_has_no_score_attributes`, `test_bear_prompt_hides_l1_score`, `test_same_round_rerun_sees_the_prior_output`, `test_cli_research_unknown_theme_exit_1`.
- `tests/test_l3_data.py::test_members_from_store_uranium` — 실제 DuckDB 가 필요한 `data` 마커 테스트다(`make check` 에서 빠진다).
- `tests/_l3_synth.py` 가 합성 스캔 디렉터리를 만든다.
- **빈틈**: pre=`n/a`·post=판정 조합(관찰 1), `--asof` 가 최신 스캔보다 늦은 경우(관찰 2), 일부 구성원 탈락 경고(관찰 3)를 재는 테스트가 없다. `members_from_store` 는 data 마커 하나뿐이라 CI 에서 SQL 이 한 번도 돌지 않는다.
