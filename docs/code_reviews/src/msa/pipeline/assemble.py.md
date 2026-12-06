# src/msa/pipeline/assemble.py

L4 산출(`state/picks/<date≤asof>/<theme>/ranking.csv`)과 L3/사람 논지(`state/theses/<date≤asof>/<theme>.thesis.yaml` 또는 사람 논지 디렉터리)를 L5 의 파일 입력 계약(`<out>/picks.csv` · `<out>/theses/<theme>.yaml` · `assemble_report.json` · `report.txt`)으로 옮긴다 (`msa portfolio-inputs`).
파이프라인에서는 L4·L3 → L5 배선이다(배선 W1). 월간 `assemble` 단계(`pipeline/run._portfolio_step`)와 CLI 가 부른다. 새 계산·가중치는 없고 열 이름을 옮기고 빠진 것을 센다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `AssembleError` | `RefusedInput, ValueError` | — | — | `pipeline/run.py`, `cli.py` |
| `ROLE_BY_GROUP` | `ELIGIBLE→eligible`, 옛 `ANCHOR/TORQUE` | — | — | 내부 |
| `PICKS_COLUMNS`, `OMITTED_COLUMNS` | 쓴 열 / 쓰지 않은 열과 이유 | — | — | 내부, 리포트 |
| `PicksAssembly` | `(frame, excluded, counts, themes_without_picks, missing_inputs, empty_reasons, columns_omitted)` + `n_included` | — | — | `pipeline/run.py`(`asm.picks.n_included`) |
| `picks_csv_from_rankings(theme_to_ranking, *, top_per_theme=None)` | 테마별 ranking → picks 프레임 + 제외 장부 | `PicksAssembly` | `AssembleError` | `assemble_inputs`, tests |
| `thesis_input_from_l3(thesis, *, confidence_source, source_path="")` | thesis → `parse_thesis` 부분집합 | `dict` | `AssembleError` | `assemble_inputs`, tests |
| `AssembleResult` | `(asof, out_dir, picks, theses, parsed, report, report_text)` + `themes_included`/`themes_skipped` | — | — | `pipeline/run.py`, `cli.py` |
| `assemble_inputs(*, asof, themes, picks_root=None, theses_root=None, out_dir=None, human_theses_dir=None, top_per_theme=None, write=True, theses_fallback_root=None)` | 묶음 생성 + 자기 재검증 | `AssembleResult` | `AssembleError`(0개 · 디렉터리 없음 · 계약 위반), `InputError`(재검증), `OSError` | `cli.py`(`portfolio_inputs`), `pipeline/run.py` |
| `render_report(r)` | 사람용 리포트 | `str` | — | `assemble_inputs` |

## 데이터 흐름

입력
- 테마별 논지: `human_theses_dir/<theme>.yaml|.yml|.thesis.yaml` → 없으면 `theses_root/<date≤asof>/` 의 최신 → 없으면 `theses_fallback_root`(샌드박스 실행 때 진짜 `state/theses/`).
- 테마별 `picks_root/<date≤asof>/<theme>/ranking.csv` 의 최신(`l4.picks.read_ranking`).
- DuckDB·env·네트워크·git 은 쓰지 않는다.

변환
1. 논지 → `thesis_input_from_l3`. 확신도 주체는 위치(`human`/`referee`)가 기본이고, yaml 선언이 이긴다. 그중 기계 기록 `cycle_confidence_by`(첫 낱말)가 손기재 `confidence_provenance`·`cycle_confidence_source` 보다 앞선다. 그다음 `l5.inputs.parse_thesis` 로 검증하고, 게이트 편입 불가면 건너뛴다.
2. ranking → `picks_csv_from_rankings`: `group` → `role` 매핑, `rank` 순, 선택적 `top_per_theme` 상한, 티커는 먼저 온 테마가 가진다. `entry_price=price`, `adv20_usd`, `rank_score=composite`(관찰 지표), `notes` 를 채운다.
3. 남은 테마가 0 이면 `AssembleError("… 묶을 테마가 0개다 …")` — `pipeline/run.ASSEMBLE_EMPTY_MARKER` 가 이 문구로 "정상적인 0건" 을 가린다.
4. `write`: `out/picks.csv`(to_csv), `out/theses/<t>.yaml`(`dump_thesis_yaml`), `report.txt` + `assemble_report.json`(`write_snapshot`) → `load_picks`·`load_theses` 로 자기 산출물을 다시 읽어 확인한다.

출력: `state/portfolio_inputs/<asof>/`(기본) 또는 `out_dir`. 원자적이지 않다. 같은 디렉터리에 다시 쓰면 파일 단위로 덮어쓴다(아래 1번).

## 불변식·규칙

- §1: `top_per_theme` 은 사람이 주는 상한이지 L4 규칙이 아니라고 docstring 과 리포트가 적는다. L4 가 내지 않는 값(`idio_vol_ann`·`tp_*`·`split_first_leg` 등)은 만들어 넣지 않고 `OMITTED_COLUMNS` 에 이유를 남긴다.
- §2: 건너뛴 테마·제외된 종목·빈 값 열을 수와 사유로 리포트에 모두 찍는다. 0건이 "앞 테마가 티커를 다 가져가서" 인지 "라벨이 없어서" 인지를 `empty_reasons` 로 구별한다.
- §4: 종목은 L4 의 결정론 산출을 옮길 뿐이다. 논지에서는 `claim`·트리거·무효화만 옮기고 종목 명단은 받지 않는다.
- §8: 리포트 꼬리 "주문은 내지 않는다".

## 심층 리뷰

1. **버그 의심 · VERIFIED** — 출력 디렉터리를 비우지 않는다. `write` 경로는 `out.mkdir(parents=True, exist_ok=True)` 뒤 `included` 테마의 yaml 만 쓰고, 이전 실행이 남긴 `out/theses/<다른 테마>.yaml` 은 그대로 둔다. 그러고 나서 `load_theses(out / "theses")` 가 디렉터리의 **모든** yaml 을 읽으므로, 같은 `asof` 로 테마 구성을 바꿔 다시 돌리면(월간 재실행, `msa portfolio-inputs --themes` 변경) 이번에 빠진 테마의 논지가 L5 입력에 섞인다. picks.csv 에는 그 테마 행이 없다. L5 가 이것을 어떻게 다루는지는 확인하지 않았다(SUSPECTED). 그러나 "묶음 = 이번 실행" 이라는 계약은 깨진다.
2. **위험 · VERIFIED** — 논지와 명단의 날짜를 따로 고른다. `tpath = _find_latest(troot, asof_s, thesis_filename(theme))` 와 `rpath = _find_latest(proot, asof_s, f"{theme}/ranking.csv")` 가 서로 독립이라, 한 달 전 ranking 과 오늘 thesis(또는 그 반대)가 짝지어질 수 있다. `sources[*].thesis_date`·`picks_date` 로 리포트에 남으므로 조용하지는 않지만 경고나 허용 차이 검사는 없다. 월간 경로에서는 같은 `asof` 로 picks 를 방금 썼으므로 실제로는 맞는다.
3. **개선 · VERIFIED** — `_find_human_thesis` 가 `pipeline/run.py` 에 같은 본문으로 한 벌 더 있다. 탐색 순서(`.yaml`→`.yml`→`.thesis.yaml`)를 바꾸면 두 곳이 갈라진다.
4. **개선 · VERIFIED** — 모듈 수준 `assert set(ROLE_BY_GROUP.values()) <= set(PICK_ROLES)` 는 `python -O` 에서 사라진다. 계약 확인이라면 테스트로 옮기는 편이 확실하다.
5. **개선 · VERIFIED** — `_declared_source(raw)` 가 테마마다 두 번 불린다(`thesis_input_from_l3` 안에서, 그리고 `sources[...]["confidence_source_by"]` 에서). 결과는 같지만 두 번째 호출이 예외를 낼 수 있는 자리가 `try` 밖이다. 첫 호출이 통과했다면 두 번째도 통과하므로 실제 위험은 없다.
6. **좋은 점 · VERIFIED** — 쓰고 나서 `load_picks`·`load_theses` 로 자기 산출물을 다시 읽어 계약 위반을 즉시 터뜨린다. 기계가 쓴 `cycle_confidence_by` 가 손기재보다 앞서도록 순서를 바로잡아, 캘리브레이션에서 사람 판단이 referee 실적으로 집계되는 경로를 막았다. 읽지 못하는 `cycle_confidence_by` 는 거부한다.
7. **좋은 점 · VERIFIED** — 가격 DSL `check` 블록을 일부러 옮기지 않는 이유(점검은 원본 thesis 스냅샷을 읽는다)를 `_OBS_KEYS` 주석이 밝힌다.

## 테스트

- `tests/test_pipeline_assemble.py` — 역할 매핑·제외 집계, `top_per_theme`, 빈 값 열 보고, 비 L4 프레임 거부, `load_picks` 왕복, thesis 부분집합 왕복·선언 주체 우선·계약 위반 보존·게이트 불가 전파, 묶음 생성·no-write·전부 건너뜀 예외·사람 논지·깨진 thesis·`build_portfolio` 연결·CLI·실데이터(`data` 마커)·기계 주체 우선·읽지 못하는 주체 거부·티커 겹침 사유·폴백 루트.
- 간접: `tests/test_pipeline_run.py`(계약 위반 → failed, 0건 → skipped), `tests/test_l4_axes.py`.
- 빈 곳: (1) 같은 `out_dir` 에 테마 구성을 바꿔 다시 쓸 때 낡은 yaml 이 남는 경우. (2) thesis 날짜와 picks 날짜가 다를 때의 표기.
