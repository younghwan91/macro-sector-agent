# src/msa/l4/picks.py

`msa picks <theme>` 의 오케스트레이션이다. 특성(`features.build_features`) → 하드 제외(`axes.hard_filters`) → 관찰 지표(`axes.score`·`barbell.classify`) → 파일(`ranking.csv`·`excluded.csv`·`report.txt`·`meta.json`) 순서로 돈다.
2026-08-24 이후 선정 규칙은 **하드 제외를 통과한 적격 종목 전부 · 테마 내 동일가중** 하나다. 이 모듈의 산출물은 L5 입력(`pipeline/assemble.py` → `picks.csv`)과 일간 다이제스트(`pipeline/daily.py`)가 읽는다. 오늘의 경로 전용이며, 백테스트는 같은 계산을 `backtest.month_panel` 로 따로 부른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `ineligible_banner` | `(head: ThesisHead)` | 경고 줄 목록(편입 가능이면 `[]`) | — | `render_report` |
| `order_ranking_columns` | `(ranking)` | 열 순서를 바꾼 표(열은 버리지 않는다) | — | `rank_theme`, `tests/test_l4_picks_report.py` |
| `read_ranking` | `(path)` | index ticker 표 | `FileNotFoundError`, `ValueError`(필수 열 `group·rank·composite` 없음) | `pipeline/assemble.py`, `tests/test_pipeline_assemble.py` |
| `PicksResult` | frozen dataclass(`theme, asof, ranking, excluded, barbell, features, meta, report, out_dir`) | — | — | `pipeline/run.py`, `pipeline/daily.py` |
| `rank_theme` | `(fs, *, top=DEFAULT_TOP)` | `(ranking, excluded, barbell)` | `AssertionError`(특성 열 누락) | `run_picks`, `tests/test_l4_axes.py`, `tests/test_l4_data.py` |
| `run_picks` | `(theme_id, *, asof=None, top=4, write=True, themes_path=None, out_root=None, allow_fetch=True, with_physical=True)` | `PicksResult` | `StoreError`(구성원 0 등), `KeyError`(테마 없음) | `cli.py`, `pipeline/run.py`, `pipeline/daily.py`, 테스트 |
| `judgment_cells` | `(ticker, row)` | 표 한 줄의 칸 목록 | — | `judgment_table`, `pipeline/daily.py`(md·텔레그램) |
| `judgment_table` | `(ranking)` | 명단 표 줄 목록 | — | `render_report`, 테스트 |
| `excluded_lines` | `(excluded)` | 제외 줄 목록 | — | `render_report`, `pipeline/daily.py`, 테스트 |
| `render_report` | `(fs, ranking, excluded, bb, meta, *, theme_name="", thesis=None)` | 리포트 문자열 | `KeyError`(meta 블록 누락) | `run_picks` |
| 상수 | `SELECTION_GROUP = "ELIGIBLE"`, `JUDGMENT_COLUMNS`, `VCP_DEFECT_NOTE`, `TABLE_HEADERS` | — | — | `pipeline/daily.py`, `pipeline/assemble.py`·`l5/inputs.py`(주석상 계약), 테스트 |

## 데이터 흐름

- 입력:
  - `state/themes.yaml`(`load_themes`), DuckDB `MSA_DUCKDB`(`Store(p.duckdb)`), `membership_from_store`.
  - 특성은 `build_features(store, theme, membership, asof, ...)` 가 만든다. 재무는 `datekey ≤ asof` · 최초 보고분, 가격은 `asof` 이하다. **이 모듈은 오늘의 경로**이고, `asof` 기본값은 스토어 최종일(2026-09-10 에 멈춰 있다)이다. 스냅샷 지표도 PIT 로 통일돼 있다(`features.py` 머리말).
  - 논지: `msa.thesis.thesis_head(theme_id, asof or fs.asof)` — **요청한 asof** 기준으로 그 이전 논지를 찾는다.
- 변환 (`run_picks` → `rank_theme`):
  1. 비상장 구성원 → `excluded` 의 `stage="listing"`(폐지 / 10거래일 내 가격 없음).
  2. `axes.hard_filters(fs.frame)` → `excluded` 의 `stage="hard_filter"`(지금은 E1·E2 만 걸린다).
  3. 적격 표에 `axes.score` — 3축 백분위·`composite`·`rank` 는 적격 집합 안에서 계산된다.
  4. `barbell.classify` → `barbell_obs` 열(관찰). `group` 은 전원 `ELIGIBLE`. `survival_unjudged` 열(E4·E5·E6 사유).
  5. `order_ranking_columns`: `group, barbell_obs, rank` → `JUDGMENT_COLUMNS` → 나머지.
  6. `meta.json`: 유니버스 계수, `selection` 블록, `barbell_observation`, `filters_unapplied`(`_unapplied_filters`), `inputs_unavailable`/`unused`, 종목별 축 결측, `nd_basis_counts`, `theme_stats`, `axes.declared_constants()`, 논지.
  7. `render_report`: 논지 머리 → 편입 불가 배너 → 계수 줄 → 선정 문단 → 바벨 관찰 → 없는 입력·걸지 못한 필터 → 테마 통계 → 명단 표 → VCP 주의 → 제외 → 상세 블록.
- 출력: `state/picks/<fs.asof>/<theme>/{ranking.csv, excluded.csv, report.txt, meta.json}`(`write_snapshot`). 디렉터리 날짜는 데이터 기준일(`fs.asof`)이다.

## 불변식·규칙

- **§4**: 종목 선정은 하드 제외 통과 여부 하나로 결정된다. `ranking` 의 행 수는 `top` 과 무관하다(`rank_theme` docstring, `test_selection_is_every_eligible_stock_regardless_of_top`).
- **§2**: 제외는 전부 `excluded.csv` 에 사유와 함께 남고, 리포트의 `excluded_lines` 가 "한 행도 접지 않는다". 미적용 필터 계수·미판정 사유·꺼진 감점·미구현 ETF 대체(`etf_fallback_implemented: False`)를 매번 적는다. `read_ranking` 은 필수 열이 없으면 다른 형식을 조용히 읽지 않는다.
- **§1**: 동일가중은 "가중치를 정하지 않은 것" 이라고 리포트가 명시한다. `top`(4)은 관찰용 라벨 수다.
- **§7·§8**: 리포트 마지막 줄이 "측정값 · 투자 조언이 아님 · 성과 수치 없음" 을 적는다.
- **편입 불가 테마**: `ineligible_banner` 가 논지 없음·출처 표기 없음·게이트 불통과를 구분해 "후보 명단이 아니다" 를 먼저 적는다.

## 심층 리뷰

1. **버그 의심 · VERIFIED — 명단 표의 ND 칸이 현행 `nd_basis` 값을 모른다.**
   `_nd_cell` 은 `f"{v}x" if basis == "ebitda" else (f"{v}x(시총)" if basis == "mcap" else f"{v}x(?)")` 이다. 그런데 `features.fundamental_features` 는 2026-08-25 이후 `"mcap"` 을 내지 않고 `"mcap_nonpos"`·`"mcap_missing"` 을 낸다(`_ND_BASIS_TEXT` 는 둘 다 안다). 그래서 EBITDA ≤ 0 또는 EBITDA 결측 종목은 표에서 전부 `0.4x(?)` 로 찍힌다. `judgment_cells` 는 `pipeline/daily.py` 의 마크다운 다이제스트와 텔레그램 줄에서도 같은 함수로 쓰이므로 세 산출물 모두에 퍼진다. 상세 블록(`_stock_block`)은 `_ND_BASIS_TEXT` 를 써서 올바르게 찍으므로 같은 리포트 안에서 표와 블록이 다르게 말한다. `tests/test_l4_picks_report.py` 는 옛 값 `nd_basis="mcap"` 으로만 검사해서 이 경로를 놓친다.
2. **버그 의심 · VERIFIED — "걸지 못한 하드 필터" 절이 E3 가 일부 종목에 걸린 것처럼 적는다.**
   `render_report` 는 고정 문구로 `"E3 는 대용치 maturity_wall_12m(debtc/시총) 이 있는 종목에서만 걸린다 — 없다고 제외하지 않는다"` 를 싣는다. 2026-08-26 이후 `axes.hard_filter_flags` 의 E3 는 전원 `False` 다(`docs/06` §2.1.3). 또 `_unapplied_filters` 의 `n_unapplied` 는 결측·금융업만 세므로, "평가 대상 N 중 입력 없음 M" 은 나머지 N−M 이 E3 를 통과한 것처럼 읽힌다. 같은 절의 E2 줄도 금융업 면제를 포함한 수를 "`{column}` 결측" 이라고 적는다. `CLAUDE.md` §2 가 경계하는 "필터가 있는 척" 이 리포트 문구 수준에서 남아 있다. 근원은 `axes.unapplied_filter_flags` 다(그 파일 리뷰 참조).
3. **버그 의심 · VERIFIED(코드 경로) — 재무 없는 적격 종목의 `red_flags` 가 문자열 `"nan"` 으로 찍힌다.**
   `_txt` 는 `str(r.get(key, "") or "")` 인데 `float('nan')` 은 참이라 `or ""` 를 건너뛰고 `"nan"` 이 된다. 2026-08-26 이후 E5(재무 없음/낡음) 종목은 제외되지 않고 명단에 남고, 그 종목들은 `features.build_features` 에서 `frame.join(ff)` 의 `red_flags` 가 NaN 이다. 따라서 `_table_flags` 가 `레드플래그[nan]` 을, `_stock_block` 이 `· 레드플래그 [nan]` 을 찍는다. `penalties` 는 `axes._join_nonempty` 가 만든 문자열이라 문제가 없다. 다이제스트는 `pipeline/daily.py` 가 텍스트 열의 NaN 을 `""` 로 정규화하므로 걸리지 않고, 이 모듈의 `report.txt` 에만 나타난다.
4. **위험 · VERIFIED — 런웨이 대체 표시가 4행 대체를 숨긴다.**
   `_stock_block` 의 `rb_txt = "" if rb is None or pd.isna(rb) or float(rb) == 4 else f"({int(rb)}Q 기준)"` 는 `runway_basis_q == 4` 이면 아무것도 붙이지 않는다. `features.fundamental_features` 는 TTM 이 span 300일 규칙으로 무효일 때도 마지막 4행 평균으로 대체하고 basis 를 4 로 적으므로, 그 경우 리포트는 정규 TTM 과 구분되지 않는다(`features.py` 리뷰 1).
5. **개선 · VERIFIED — 모듈 docstring 표의 `excluded.csv` 설명이 낡았다.**
   "제외된 모든 종목과 사유 (폐지·재무 없음·하드 필터)" 라고 하지만 재무 없음(E5)은 2026-08-26 이후 제외가 아니라 `survival_unjudged` 열로 명단에 남는다.
6. **개선 · VERIFIED — 데이터 기준일과 논지 기준일이 갈릴 수 있다.**
   `thesis_head(theme_id, asof or str(fs.asof.date()))` 는 요청 asof 로 논지를 찾고, 출력 디렉터리와 숫자는 `fs.asof`(스토어 최종일로 잘림)다. 주석이 이유(스토어가 뒤처져도 존재하는 논지를 숨기지 않는다)를 밝혔고 PIT 위반은 아니다. 다만 리포트 머리의 `asof` 는 `fs.asof` 만 보여 주므로, 논지가 데이터 기준일보다 뒤의 것일 수 있다는 사실이 리포트에 드러나지 않는다.
7. **좋은 점 · VERIFIED** — `rank_theme` 이 순수 함수이고 모든 구성원을 `listing`/`hard_filter`/적격 중 하나로 계상한다(`test_rank_theme_accounts_for_every_member`). 표 폭을 `_dw`(동아시아 폭)로 계산해 한글 열이 밀리지 않는다. `_is_true` 가 결측을 "아니오" 가 아니라 "표시 안 함" 으로 둔다.
8. **좋은 점 · VERIFIED** — 0 나눗셈·NaN 표시가 포매터마다 방어돼 있다(`_usd_compact`·`_price`·`_q` 의 `n/a`, `anchor_share` 의 NaN 처리). 순위 NaN 은 `axes.score` 가 맨 뒤로 보낸다.

## 테스트

- `tests/test_l4_picks_report.py` (6개): 판단 재료 열 순서, 명단 표 내용, 제외 줄, 논지 머리(PIT·없음 표시), `_usd_compact`.
- `tests/test_l4_axes.py`: `rank_theme` 계수·빈 적격·선정 = 적격 전부·라벨 균일·관찰 열 하위 호환·꺼진 감점 공지·금융업 미적용.
- `tests/test_l4_data.py::test_picks_rare_earth_smoke`(data 마커), `tests/test_pipeline_assemble.py`(`read_ranking`), `tests/test_pipeline_daily.py`·`tests/test_pipeline_run.py`(`run_picks` 경유).
- 공백:
  - `nd_basis ∈ {mcap_nonpos, mcap_missing}` 의 표 칸 테스트가 없다(심층 리뷰 1).
  - `render_report` 전체를 합성 `FeatureSet` 으로 그려 보는 테스트가 없다. "걸지 못한 하드 필터" 절·`ineligible_banner`·`_stock_block` 의 문구가 회귀 보호를 받지 않는다(심층 리뷰 2·3·4).
  - `red_flags` 가 NaN 인 행의 표시 테스트가 없다(심층 리뷰 3).
