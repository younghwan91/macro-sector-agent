# src/msa/l1/scan.py

`msa scan` 의 오케스트레이션이다 — 스토어 → 구성원 배정 → (미분류 시총 관문) → 패널 → 재무 → ETF·실물 → 지표 →
스코어보드 → `state/scans/<데이터 기준일>/` 스냅샷. `prepare_inputs` 는 `msa backtest l1`·`l1-structures` 도 같은 경로로
쓴다(관문만 생략). `msa run daily`·`run monthly` 가 `run_scan`·`write_scan_snapshot` 을 부르고, L3·ops·assemble 이 `scan_dirs` 로
디스크의 스냅샷을 찾는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `UNCLASSIFIED_MCAP_MAX = 0.05`·`ETF_CORR_MIN = 0.85` | 선언 | — | — | 내부 |
| `ScanResult` | `(scoreboard, indicators, coverage, meta, out_dir)` | — | — | `pipeline/run.py`, `pipeline/daily.py` |
| `ScanInputs` | `(themes, membership, panel, fund, physical, etf, indicators, unclassified_mcap, store_meta)`; `fingerprint`, `store_end`, `info()` | — | — | `l1/backtest.py`(`load_inputs`) |
| `unclassified_mcap_share(store, membership, meta)` | 생존 시총 기준 미분류 비율 + 결측 수 | `dict` | 스토어 오류 | 내부 |
| `etf_proxy_corr(panel, themes, etf, asof)` | 12M 일별 상관과 실제 쓴 심볼 | `(Series, Series)` | — | 내부 |
| `load_or_build_fund(store, membership, fc, *, force, end=None)` | 재무 캐시 | `FundPanel` | `StoreError` | 내부 |
| `load_or_build_indicators(panel, fund, physical, themes, fc, *, force, compute_vcp)` | 지표 캐시 | `Indicators` | — | 내부 |
| `prepare_inputs(*, force, compute_vcp, allow_fetch, themes_path, coverage_gate)` | 입력 전부 | `ScanInputs` | `StoreError`(구성원 0, 미분류 ≥ 5%, SPY 없음 등) | `l1/backtest.py` |
| `clamp_asof(asof, store_end)` | 스토어 최종일로 내림 + 내렸는지 | `(Timestamp, bool)` | `ValueError`(날짜 형식) | 내부, `tests/test_l1_pipeline.py` |
| `asof_note(meta)` | "asof 를 내렸다" 한 줄 | `str` | — | `pipeline/run.py`, `pipeline/daily.py`, 테스트 |
| `run_scan(*, asof, themes_path, out_root, force, write, allow_fetch, compute_vcp)` | 스캔 전체 | `ScanResult` | 위 예외들 | `cli.py`(`scan`), `pipeline/run.py`, `pipeline/daily.py`, 테스트 |
| `write_scan_snapshot(scan, out_root=None)` | 메모리 결과 → 디스크 | `Path` | IO 오류 | `pipeline/daily.py`, 테스트 |
| `scan_dirs(root=None)` | `state/scans/<날짜>/` 목록 | `list[(date, Path)]` | — | `l3/contracts.py`, `ops/rejections.py`, `ops/__init__.py`, `pipeline/run.py`·`daily.py`·`assemble.py`, 테스트 |
| `render_report(sb, cov, meta)` | `report.txt` | `str` | `KeyError`(메타 키) | 내부, `ops/reproduce.py`, `tests/test_ops_reproduce.py` |

## 데이터 흐름

**입력**

- `state/themes.yaml`(`load_themes(themes_path)`).
- DuckDB(`MSA_DUCKDB`): `tickers` 메타(배정), `latest_mcap()`(미분류 비율), `prices`·`fundamentals`·`actions`(패널·재무), `store.meta()`.
- ETF: `etf_prices_or_empty(etf_symbols(themes), store=store, absent_expected=True)` — 스토어가 ETF 를 선언하면 `prices`,
  아니면 벌크 `funds.csv.zip`.
- 실물·CPI: `load_physical(allow_fetch=…)` — FRED 캐시(없고 키가 있으면 네트워크), 수동 CSV.
- 캐시: `state/cache/l1_{panel,spy,fund,fund_ss,fund_actions,indicators}_<fp>.*`.

**변환**

1. `prepare_inputs` — 배정 → 관문(`share < 0.05` 가 아니면 예외, NaN 도 실패) → `build_panel` → 같은 지문으로 `load_or_build_fund`
   (`end = store_end`) → ETF·실물 → `load_or_build_indicators`(캐시 메타의 `physical_status`·`vcp_computed` 가 같을 때만 재사용).
2. `run_scan` — `clamp_asof` → `build_scoreboard(ind, themes, asof_ts, n_live=membership.counts()["n_live"])` → ETF 프록시 상관
   (최근 12M, 후보 순서대로 120일 이상 겹치는 첫 심볼) → `coverage` 표(구성원 수·프록시·축 1 선언/상태·소표본) → `meta`.
3. `write_scan_snapshot` — `scoreboard.csv`·`indicators.csv`(그 버킷의 전 지표, 블록 순)·`indicator_pct.csv`·`coverage.csv`·`meta.json`·`report.txt`.

**출력**: `ScanResult` 와 `state/scans/<asof>/` 6개 파일. `asof` 는 버킷 라벨(월말)이 아니라 **데이터 기준일**이다.

**PIT**: 오늘의 스캔 경로다. 지표 단계는 `fundamentals.py` 가 PIT 로 통일했으므로 PIT 표의 "자기이력 백분위·자본 사이클 = 필요"
를 만족한다. 스냅샷 성격의 값 둘은 PIT 가 아니다 — 미분류 시총 비율(`latest_mcap`, 오늘)과 소표본 판정용 `n_live`(오늘의
`is_delisted`). 과거 `--asof` 로 돌릴 때 이 둘이 문제가 된다(심층 2).

## 불변식·규칙

- **§2**: 미분류 시총 비율 ≥ 5% 면 스캔을 멈춘다(`docs/01` §5). 시총 결측을 0 으로 덮는 동작은 유지하되 몇 종목이 덮였는지
  (`n_missing_mcap*`)를 세고 보고서에 "관문이 통과 쪽으로 틀린다" 고 적는다. asof 를 내렸으면 메타·보고서·다이제스트가 같은 문구
  (`asof_note`)로 적는다. ETF 대안 심볼을 쓰면 `etf_proxy_used` 로 남긴다. 축 1 집계는 스코어보드 한 곳에서만 센다(`_axis1_counts`).
- **§8**: 보고서 끝에 "이 표는 측정값이다. 투자 조언이 아니며 집행은 사람이 한다" 를 찍는다.
- **§1**: `UNCLASSIFIED_MCAP_MAX = 0.05`·`ETF_CORR_MIN = 0.85` 는 `docs/01` 의 선언값이다.

## 심층 리뷰

1. **위험 · VERIFIED** — `load_or_build_indicators`: `if im.get("physical_status") == phys_sig and im.get("vcp_computed") == compute_vcp:`
   로 캐시를 재사용한다. `phys_sig` 는 테마별 **상태 문자열**뿐이라(`physical.py` 리뷰 심층 1) FRED·수동 CSV 를 갱신해도 서명이 같다.
   지문은 스토어 최종일을 포함하는데 스토어가 2026-09-10 에서 멈춰 있으므로, 참조 시계열을 새로 받아도 `msa scan`·`msa run daily` 는
   `--force` 없이 **옛 축 1 판정**(`verdict_post_ss`)을 낸다. 축 1 은 L3 가치함정 판별의 중심 축이다. 서명에 시리즈 최종일·길이를
   넣으면 비용 없이 막힌다.
2. **위험 · VERIFIED** — `run_scan` 은 과거 `--asof` 로 불려도 `counts = inp.membership.counts()`(오늘의 `is_delisted`)를 `n_live` 로
   넘긴다. 그 결과 과거 버킷의 스코어보드에서 `small_sample` 플래그와 `top_k` 감점, `coverage.csv` 의 `n_live`·`small_sample` 이 **오늘
   기준**이다. 산출물은 `state/scans/<과거 날짜>/` 로 저장되고 L3 는 `scan_dirs` 로 "그 이하 최신 스냅샷" 을 고르므로 과거 재현이
   오늘 정보와 섞인다. 메타에 "n_live 는 오늘 기준" 표시가 없다. 백테스트는 같은 이유로 `n_listed` 를 대용으로 쓴다
   (`backtest.small_sample_history`) — 과거 asof 에서도 그 대용을 쓰거나 최소한 메타에 적는 편이 일관적이다.
3. **개선 · VERIFIED** — `cov["small_sample"] = cov["n_live"] < cov["min_constituents"]` 는 구성원이 0인 테마(`counts.reindex(themes.ids())`
   에서 NaN)를 `False` 로 둔다. 그런 테마는 패널에 없어 스코어보드에서도 빠지고 `panel.built_from["themes_without_prices"]` 에만
   남는다. 보고서 본문(`render_report`)은 이 목록을 싣지 않는다 — 메타에는 있지만 사람이 읽는 줄에는 없다.
4. **좋은 점 · VERIFIED** — `prepare_inputs` 의 관문이 `if not (uncls["share"] < UNCLASSIFIED_MCAP_MAX)` 로 쓰여 있어 비율이 NaN
   (분모 0)일 때도 **막는 쪽**으로 실패한다.
5. **좋은 점 · VERIFIED** — `clamp_asof` 가 "스토어가 뒤진 것" 과 "미국 장이 아직 안 열린 것" 을 `last_possible_us_session()` 으로
   구분해 KST 에서 하루 18시간 나던 거짓 경고를 없앴고, 내렸다는 사실은 두 경우 모두 메타(`asof_clamped`·`asof_requested`)에 남긴다.

## 테스트

- `tests/test_l1_pipeline.py`: `test_scan_dirs_lists_dated_snapshots`, `test_axis1_counts_come_from_the_scoreboard_only`,
  `test_clamp_asof_*` 2종, `test_asof_note_is_empty_unless_clamped`.
- `tests/test_ops_reproduce.py`: `render_report` 재현성. `tests/test_pipeline_run.py`·`tests/test_pipeline_daily.py`: `run_scan`·
  `write_scan_snapshot` 을 가짜로 바꿔 파이프라인 배선을 본다.
- 공백: `prepare_inputs`·`load_or_build_indicators` 의 캐시 유효성(특히 참조 내용이 바뀌었을 때), `unclassified_mcap_share`
  (Shell 제외·결측 0 덮기·분모 0), `etf_proxy_corr` 의 대안 심볼 선택, 과거 asof 에서의 `n_live` 출처 — 단위 테스트가 없다.
