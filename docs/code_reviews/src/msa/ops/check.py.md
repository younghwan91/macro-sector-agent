# src/msa/ops/check.py

`msa check` 의 본체다. 보유 포지션(`state/positions.yaml`)과 각 포지션의 저널 thesis 스냅샷을 읽어 트리거·무효화(가격 DSL), Tier-2 자본 스탑, 사다리 2·3단, 시간 스탑, TP 를 측정하고 알림 객체와 점검 저널 초안을 만든다.
파이프라인에서는 운영 계층의 점검 단계다. `msa check`, `msa run weekly`(`run_cadence_check(mode="weekly")`), `msa run daily`(같은 함수, `mode="daily"`)가 공유한다. 주문은 내지 않는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `TIME_STOP_WARN_DAYS` | `30` | — | — | 내부 |
| `PriceSource` | Protocol `closes(ticker, end) -> Series` | — | — | 타입 |
| `DictPriceSource(data)` | 테스트용 메모리 가격 | — | — | tests |
| `StorePriceSource(store, lookback_days=400)` | `prefetch(tickers, end)`, `closes(ticker, end)` | `pd.Series` | `StoreError` 는 삼키고 빈 프레임 | `cli.py`(`check`), `pipeline/run.py`(`run_cadence_check`) |
| `ConditionStatus` | dataclass + `changed` | — | — | 내부 |
| `prior_statuses_by_theme(jdir)` | 테마별 최신 점검 저널의 `after` | `dict[str, PriorStatuses]` | `yaml.YAMLError` | `run_check` |
| `evaluate_conditions(thesis, prior, prices, asof)` | 트리거·무효화 판정 | `list[ConditionStatus]` | `KeyError`/`ValueError`(DSL 필수 키 누락) | `check_position` |
| `dsl_tickers(thesis)` | DSL 이 참조하는 티커 | `set[str]` | — | `run_check` |
| `LadderStatus`, `TpStatus`, `PositionCheck` | 결과 dataclass | — | — | 내부, `pipeline/*` |
| `check_position(pos, thesis, prior, prices, asof)` | 포지션 하나 점검 + 알림 | `PositionCheck` | `WordingViolation`(알림 문구) | `run_check` |
| `CheckReport` | `asof, mode, positions, alerts, out_dir, problems, unchecked` + `render()` | — | — | `pipeline/run.py`, `pipeline/daily.py`, `cli.py` |
| `run_check(*, asof, mode, prices, positions_path, journal_dir, repo_root, out_root, positions=None)` | 전체 실행 + 산출물 | `CheckReport` | `StateFileError`, `ThesisInvalid`, `WordingViolation`, `OSError` | `cli.py`, `pipeline/run.py` |

## 데이터 흐름

입력
- `state/positions.yaml` → `state_files.load_positions` (파일이 없으면 빈 목록).
- 포지션별 `thesis_snapshot`(저장소 상대 경로, 예: `journal/...thesis.yaml`) → `journal.load_snapshot`.
- `journal/*.md` 중 `type: check` 의 front matter → 테마별 직전 상태.
- DuckDB `~/data/us_micro.duckdb` (`Store.prices(..., columns=["ticker","date","close"])`, 읽기 전용) — `end − 400일` 부터 `end` 까지의 조정 종가.
- env·git·네트워크는 쓰지 않는다 (텔레그램은 호출자가 `alerts.deliver` 로 한다).

변환 (`run_check`)
1. `status: proposed` 행은 `unchecked` 목록에만 올린다.
2. `open` 행마다 스냅샷 파일이 없으면 `problems` 에 적고 건너뛴다.
3. 포지션 티커와 DSL 티커를 한 질의로 `prefetch` 한다.
4. 저널을 한 번 읽어 테마별 직전 상태를 만든다.
5. `check_position`: 마지막 종가, 트리거/무효화 판정(확정 상태 `met/missed/fired` 는 유지, DSL 이 없으면 `manual`), 사다리(가격 AND 논지), Tier-2(TP1 체결 후 본전, `l5.ladders.tier2_rules` 로 다시 계산해 1% 넘게 어긋나면 문제), 시간 스탑(당일은 경과), TP(가격 단계, 러너 트레일/10주선)를 차례로 본다. 끝에 `_alerts_for` 가 `format_alert` 로 문구까지 만든다.
6. `out_root` 가 있으면 `write_snapshot(<out_root>/<asof>/, report.txt, positions.json)` 을 쓰고, 테마별 `journal-draft-<theme>.yaml` 을 `dump_yaml` 로 쓴다.

출력: `state/checks/<asof>/report.txt` · `positions.json` · `journal-draft-*.yaml`. `alerts.json` 은 호출자의 `deliver` 가 같은 디렉터리에 쓴다. 저널(`journal/`)은 쓰지 않는다.

원자성·멱등성: 파일마다 직접 `write_text` 를 하므로 원자적이지 않다. 중간에 죽으면 `report.txt` 만 있고 초안은 없는 상태가 된다. 같은 `asof` 로 재실행하면 덮어쓰므로 파일은 멱등이다. 다만 판정 자체는 저널이 갱신되기 전까지 매일 같은 "변화" 를 다시 낸다(아래 3번).

## 불변식·규칙

- §8: 모듈과 리포트 꼬리가 "주문은 내지 않으며 집행은 사람이 한다" 를 적는다. 기계는 저널을 쓰지 않고 초안만 남긴다.
- §6: 저널은 읽기만 한다. 확정은 사람이 `msa journal new --from` 으로 한다.
- §2: 가격이 없으면 `problems` 에 "가격 기반 판정 전부 불가", DSL 을 평가할 수 없으면 `manual` + 사유, 스냅샷이 없으면 그 포지션을 "점검하지 않았다" 고 적는다.
- §1: `TIME_STOP_WARN_DAYS=30`, 사다리 3단 해석("충족 ≥1 AND 2단 체결")은 선언이라고 docstring 이 밝힌다.

## 심층 리뷰

1. **위험 · VERIFIED** — 가격 신선도를 보지 않는다. `check_position` 은 `close = float(s.iloc[-1]) if not s.empty else None` 으로 `asof` 이하의 **마지막 관측치**를 날짜 확인 없이 "종가" 로 쓰고, 리포트 머리는 `포지션 점검 · {self.asof}` 만 적는다. 스토어가 2026-09-10 에 멈춰 있으므로 오늘 실행하면 약 3개월 전 종가로 Tier-2·사다리·TP 를 판정하면서 그 사실을 어디에도 적지 않는다. CLAUDE.md 운영 절("리포트의 낙폭·가격은 스토어 기준일 기준이라고 적는다")을 이 리포트는 지키지 못한다. 시간 스탑만 `asof` 달력으로 계산되므로 가격 판정과 시간 판정의 기준일이 서로 다르다.
2. **위험 · VERIFIED** — 문구 위반이 점검 전체를 죽인다. `_alerts_for` 의 `mk(AlertKind.TP_MET, level=t.level, condition=t.detail, detail=t.detail, close=pc.close)` 에서 `t.detail` 은 `f"종가 {close} vs {t.price:.2f} — {t.condition}"` 이고, 여기 사람이 쓴 TP 문구가 들어간다. `format_alert` 는 이 원문을 문구 검사에서 빼지 않으므로(`alerts.agent_prose` 는 `TP_MET` 을 모른다), 문구에 "권장"·"추천" 이 있으면 `WordingViolation` 이 `check_position` → `run_check` 로 그대로 올라간다. `condition` 과 `detail` 에 같은 값을 넣어 알림 본문이 같은 문장을 두 번 찍는 것도 덤이다.
3. **위험 · VERIFIED** — 반복 알림. 기계가 `fired` 로 판정해도 사람이 점검 저널을 추가하기 전까지 prior 는 스냅샷의 `pending` 그대로다. 그래서 `c.status == "fired" and (c.changed or c.prior != "fired")` 가 매일 참이 되고, `msa run daily --send` 가 같은 무효화 알림을 매일 다시 보낸다. 사다리·TP·Tier-2 도 체결이 `positions.yaml` 에 반영될 때까지 같다. 의도된 동작일 수 있으나 문서(docs/09 §3 "즉시")는 반복 여부를 말하지 않는다. `test_prior_fired_status_is_kept_and_not_realerted` 는 prior 가 이미 `fired` 인 경우만 본다.
4. **위험 · VERIFIED** — 러너 트레일의 고점은 `since = s.loc[pd.Timestamp(pos.opened_at):]` 로 잡지만 `s` 는 `StorePriceSource.lookback_days=400` (달력일)로 잘린 시계열이다. 포지션을 400일 넘게 보유하면 실제 고점이 창 밖으로 밀려나 트레일 기준이 낮아진다. 같은 이유로 `drawdown_from_high` 의 `lookback_days` 가 약 275거래일을 넘거나 `price_below.days` 가 그만큼 크면 "이력 부족 — 평가 불가" → `manual` 로 떨어진다.
5. **위험 · SUSPECTED** — `StorePriceSource._query` 가 `except StoreError: return pd.DataFrame(...)` 으로 **모든** `StoreError`(스키마 드리프트 포함)를 "가격 없음" 으로 바꾼다. 포지션마다 problems 에 남으므로 조용하지는 않지만, 원인(스토어 고장인지 종목 결측인지)이 사라진다.
6. **버그 의심 · VERIFIED** — `_eval_check` 의 `float(check["level"])`, `float(check["pct"])` 는 키가 없으면 `KeyError` 를 낸다. 이 예외는 `_judge`·`evaluate_conditions`·`check_position` 어디에서도 잡히지 않아, thesis 하나의 DSL 오타가 모든 포지션의 점검을 중단시킨다. 알 수 없는 `kind` 는 `manual` 로 처리하면서 필수 키 누락만 치명적인 것은 일관성이 없다.
7. **개선 · VERIFIED** — 계층 규약 위반. `ops/__init__.py` 와 docs/09 §4 구현 노트는 "`msa.ops` 는 다른 계층 패키지를 import 하지 않는다 (L1 읽기 전용 리더 제외)" 고 적는데, 이 모듈은 `from msa.l5.ladders import tier2_rules` 를 한다. 단일 출처를 위한 선택이라면 규약 문구를 고쳐야 한다.
8. **개선 · VERIFIED** — `_journal_draft` 는 테마 단위로 `seen.setdefault((c.kind, c.observable), c)` 를 하므로, 같은 테마의 두 포지션이 서로 다른 스냅샷을 가지면 첫 포지션의 상태만 초안에 남는다.
9. **좋은 점 · VERIFIED** — Tier-2 대조를 `l5.ladders.tier2_rules` 로 다시 세워 "자본 8% 규칙이 이긴 행" 을 오지목하지 않는다. 당일을 경과로 분류(`ts_due = days_left <= 0`)한 수정도 docs/07 §4 와 맞는다.
10. **좋은 점 · VERIFIED** — `prefetch` 로 한 질의에 몰아 읽고, 메모에 없는 티커나 다른 `end` 는 종목별로 다시 읽어 결과가 같게 한다.

## 테스트

- `tests/test_ops_check.py` — manual 목록, 사다리 가격 AND 논지, 무효화 발동 알림, prior fired 유지, Tier-2 본전, 1% 불일치 경고, 시간 스탑 30일·당일, TP·러너, 가격 결측, 산출물, prefetch, 스냅샷 없음.
- 간접: `tests/test_pipeline_run.py`, `tests/test_pipeline_daily.py`, `tests/test_l5_positions.py`.
- 빈 곳: (1) 마지막 종가 날짜가 `asof` 보다 오래된 경우(스토어 정지)의 표기. (2) 사람 TP 문구에 금지어가 있을 때. (3) DSL 필수 키 누락. (4) 400일 넘게 보유한 러너의 고점. (5) 같은 테마 두 포지션의 초안 병합.
