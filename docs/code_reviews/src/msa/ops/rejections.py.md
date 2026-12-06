# src/msa/ops/rejections.py

기각 대장(`state/rejections.yaml`)의 사후 12·24개월 수익률 열(`r_12m`·`r_24m`)을 테마 EW 지수로 채우고, 사전 고정된 세 질문을 집계해 내부 감사 기록 `state/rejections-summary.md` 의 본문을 만든다. 세 질문은 (a) 하드 게이트 기각 대 편입, (b) secular_risk 기각의 사후 축 1, (c) 상위 K 대 9~15위다.
파이프라인에서는 분기 케이던스(`msa ops rejections-update`, `msa run quarterly` 가 나열)다. L1 캐시를 읽기 전용으로 쓴다 (`msa.l1.panel.load_cached_panel`, `l1_indicators_*.parquet`).

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `TOP_K`, `BELOW_K_RANGE`, `HORIZONS`, `AXIS1_COLUMNS` | 상수 (8 · (9,15) · 12/24M) | — | — | 내부 |
| `load_theme_index(cache_dir)` | 최신 L1 패널 → date × theme 누적 지수 | `DataFrame` | `FileNotFoundError`(캐시 없음) | `cli.py`(`ops_rejections_update`) |
| `load_axis1_monthly(cache_dir)` | 최신 지표 캐시의 축 1 열 | `DataFrame \| None` | `pyarrow` 오류 | `cli.py` |
| `theme_series(index)` | 테마별 `dropna` 시리즈 | `dict` | — | `update_returns`, `summarize` |
| `forward_return(index, theme, t0, months)` | t0 이후 첫 거래일 → t0+m 이후 첫 거래일 | `float \| None` | — | 내부, tests |
| `update_returns(rows, index, asof)` | 빈 r_* 만, horizon 이 지난 것만 채움 | `list[Rejection]` | — | `summarize`, tests |
| `passed_themes(jdir)` | 저널 진입 항목 `(theme, date)` | `list` | — | `summarize` |
| `question_a/b/c(...)` | 세 질문 줄 | `list[str]` | — | `summarize` |
| `RejectionSummary` | `(text, updated_rows, n_filled_12m, n_filled_24m)` | — | — | `cli.py` |
| `summarize(rows, *, index, axis1, jdir, scans_dir, asof)` | 갱신 + 본문 | `RejectionSummary` | — | `cli.py`, tests |
| `theme_index_from_returns(ret)` | 일별 수익률 → 누적 지수 | `DataFrame` | — | `load_theme_index`, tests |
| `as_dict(rows)` | `asdict` 목록 | `list[dict]` | — | tests |

## 데이터 흐름

입력
- `state/rejections.yaml`(CLI 가 `load_rejections`).
- `state/cache/` 의 L1 패널(가장 최근 fingerprint)과 `l1_indicators_*.parquet`(가장 최근 mtime).
- `journal/*.md` 의 `type: entry` front matter.
- `state/scans/<date>/scoreboard.csv` 전부(질문 c).
- DuckDB 를 직접 열지 않는다. env·네트워크·git 도 쓰지 않는다.

변환
1. `update_returns`: `getattr(r, attr) is None and _elapsed(r.rejected_at, months, asof)` 일 때만 `forward_return` 으로 채운다. 끝점이 없으면 `None` 그대로 둔다.
2. (a) hard_gate 기각과 진입 항목의 12·24M 분포를 대조한다(범위가 겹치는지만 적는다). (b) secular_risk 기각마다 12개월 뒤 첫 지표 행의 `verdict_post_ss`·`unit_cagr_10y` 를 본다. (c) 스캔 스냅샷마다 상위 8 대 9~15위의 전방 수익률을 본다.
3. 본문 머리에 "내부 감사 기록 · 리포트·README·알림에 싣지 않는다 · 임계값을 조정하지 않는다" 를 박는다.

출력: 이 모듈은 쓰지 않는다. CLI 가 `save_rejections(p.rejections, summary.updated_rows)` 를 한 뒤 `state/rejections-summary.md` 를 `write_text` 한다. 원자적이지 않고, 두 쓰기 사이에 실패하면 대장은 갱신됐는데 요약은 이전 것이 남는다. 재실행하면 이미 채운 값은 그대로 두므로(불변 규칙) 멱등이다.

## 불변식·규칙

- §1: 이 수치로 K·임계값·가중치를 옮기지 않는다는 문장이 본문과 질문 (c) 꼬리에 있다.
- §7: 출력에 중앙값·평균 수익률이 있다. 규칙은 README·리포트에 싣는 것을 금지하므로 "내부 감사 기록" 이라는 지위가 핵심이다. 이 지위는 문장으로만 지켜진다(아래 2번).
- docs/09 §4 대장 불변성: `update_returns` 는 빈 칸만 채우고, `save_rejections` 가 채워진 값 변경을 예외로 막는다.
- §2: 패널 캐시가 없으면 빈 표가 아니라 `FileNotFoundError`. 지표 캐시가 없으면 (b) 는 "측정 불가" 로 적는다.

## 심층 리뷰

1. **위험 · SUSPECTED** — 한 번 쓰면 바꿀 수 없는 값을 "가장 최근 캐시" 로 채운다. `load_theme_index` 는 `load_cached_panel(cache_dir)`(fingerprint 를 주지 않으면 가장 최근 것)를, `load_axis1_monthly` 는 `_newest(cache_dir, "l1_indicators_*.parquet")`(mtime 기준)를 쓴다. 다른 스토어(무료·합성 스토어, docs/28)나 다른 유니버스로 돈 스캔이 `state/cache/` 에 더 새 캐시를 남겼다면, 그 패널로 `r_12m`·`r_24m` 이 채워지고 **다시는 고칠 수 없다**(`check_rejections_append_only`). 패널과 지표가 서로 다른 fingerprint 에서 올 수도 있다. 요약에는 "마지막 거래일" 만 찍히고, 어느 캐시·스토어를 썼는지는 남지 않는다.
2. **위험 · VERIFIED** — §7 경계가 파일 위치에만 의존한다. `state/rejections-summary.md` 는 `.gitignore` 에 없다(gitignore 에는 `state/calibration/`·`state/checks/` 등 디렉터리만 있다). docs/09 §4 는 "`state/rejections-summary.md` … 모두 `.gitignore`" 라고 적지만 사실이 아니다. 실수로 `git add -A` 하면 테마별 평균·중앙값 수익률이 공개 저장소에 올라간다. `state/rejections.yaml`·`watchlist.yaml` 도 같은 상태(추적도 무시도 안 됨)다.
3. **위험 · VERIFIED** — `update_returns` 의 "horizon 이 지났나" 는 달력(`asof`, 기본 오늘)으로 보고, 값은 지수 끝점으로 잰다. 스토어가 2026-09-10 에 멈춘 지금은 끝점이 없어 `None` 이 남으므로 안전하다. 그러나 `forward_return` 은 `s.loc[t1:]` 의 **첫 점**을 쓰고 t1 과의 거리를 보지 않는다. 지수에 공백이 있으면(테마 구성원이 사라졌다 돌아온 경우 등) 몇 달 뒤 값이 "12M 수익률" 로 영구 기록될 수 있다.
4. **개선 · VERIFIED** — `passed_themes` 는 `except (KeyError, ValueError): continue` 로 진입 항목을 세지 않고 버린다. (a) 의 편입 표본 수가 줄어든 이유가 남지 않는다.
5. **개선 · VERIFIED** — `_newest` 는 `p.stat().st_mtime` 으로 정렬하므로 파일을 복사하거나 `touch` 하면 순서가 바뀐다. 결정 근거로 쓰기에는 약한 기준이다.
6. **좋은 점 · VERIFIED** — 세 질문의 정의를 코드 상수(`TOP_K=8`, `BELOW_K_RANGE=(9,15)`)로 고정했다. 결과가 어떻든 "컷오프를 옮기지 않는다" 를 출력에 적는다. 사후 종목 선택이 없다(테마 EW 지수만 쓴다).
7. **좋은 점 · VERIFIED** — `summarize` 가 `theme_series` 를 한 번만 만들어 (a)·(c) 의 반복 호출 비용을 줄인다. 결과는 DataFrame 경로와 같다.

## 테스트

- `tests/test_ops_rejections.py` — `forward_return` 과 horizon 이 지난 것만 갱신, 세 질문 + 불변성, 스캔 디렉터리 없음.
- 간접: `tests/test_ops_state_files.py`(대장 불변성).
- 빈 곳: (1) 캐시가 둘 이상(다른 fingerprint)일 때 어느 것을 쓰는지. (2) 지수 공백 뒤의 첫 점이 기록되는 경우. (3) `passed_themes` 가 버린 항목 수. (4) CLI 의 `save_rejections` → 요약 쓰기 사이 실패.
