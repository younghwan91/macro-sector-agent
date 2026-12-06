# src/msa/pipeline/daily.py

`msa run daily` 의 본체다. 순서는 스캔(메모리) → 상위 K + 편입 가능 테마 선정 → 테마별 L4 명단 → 직전 다이제스트와의 diff → 보유 점검 → 다이제스트(json·md) → 미판별 상위 테마 판별(L3) → 편입 가능 테마 증거 실사 → 수급·레짐·종목 노트·트리아지·리스크·관문 체인 → README 블록 → 텔레그램이다.
파이프라인에서 일간 "읽기 전용 후보 뷰" 이고 결정 케이던스는 월간이다. 단계 장부는 `pipeline/run.py` 의 `RunReport`/`StepResult` 를 공유한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `DAILY_STEPS` | 10단계 (`scan … readme`) | — | — | 내부, tests, docs/09 |
| `HONESTY_HEADER`, `TELEGRAM_MAX_CHARS=4000`, `PICK_COLUMNS`, `ALERT_CELLS`, `FLAG_MEANING`, `TRIAGE_LEAD_COLUMNS`, `TRIAGE_REFERENCE_COLUMNS` | 상수 | — | — | 내부, tests |
| `DailyResult` | `(report, digest, digest_md, out_dir, scan, selection, picks, check, telegram)` + `exit_code` | — | — | `cli.py`, `demo.py` |
| `previous_digest(daily_root, asof_s)` | `asof` 보다 앞선 최신 `digest.json` | `(date, dict) \| None` | `RunError`(파손) | `run_daily` |
| `diff_digests(cur_themes, prev, *, baseline_error=None, top_n=5)` | 진입·이탈·순위 이동·종목 신규 | `dict` | — | `run_daily`, tests |
| `roster_table_md(picks, new_top)`, `excluded_lines_md(ex, theme)`, `new_item_lines(diff)` | md 조각 | `list[str]` | — | `render_digest_md`, `build_digest_alert` |
| `sector_section_md`, `sector_verdict_md`, `balance_section_md`, `triage_section_md` | md 절 | `list[str]` | — | `render_digest_md` |
| `render_digest_md(digest)` | 사람용 다이제스트 | `str` | `KeyError`(필수 키) | `run_daily`, tests |
| `build_digest_alert(digest, asof_d, *, picks_per_theme=3)` | `DAILY_DIGEST` 알림(≤4000자 목표) | `Alert` | `WordingViolation` | `run_daily`, tests |
| `unjudged_above_best(digest)` | 최선의 편입 가능 테마보다 점수가 높은 미판별 테마 | `list[str]` | — | `_research_until_eligible`, tests |
| `build_triage_block(digest, *, resolutions_root=None)` | 트리아지 블록 | `dict` | 대장 파손 시 `TypeError`/`yaml.YAMLError` | `run_daily`, tests |
| `render_triage_csv(rows, picks_by_ticker)` | CSV 텍스트 | `str` | — | `run_daily`, tests |
| `run_daily(*, asof=None, top_k=8, extra_themes=(), picks_per_theme=5, write=True, send=False, audit=True, research=True, update_readme=True, readme=None)` | 한 번 실행 | `DailyResult` | `RunError`(인자), 그 밖에 triage 이후 블록의 예외(아래 2번) | `cli.py`(`run daily`), `demo.py` |

## 데이터 흐름

입력
- DuckDB(`run_scan(write=False)`, `run_picks(write=False)`, 점검의 `Store`), L1 캐시.
- `state/theses/**`(`all_theses`, `thesis_head`, `find_thesis`), `state/daily/<이전>/digest.json`, `state/positions.yaml`, `state/balance/*.balance.yaml`, `state/regime/`, `state/stock_notes/`, `state/evidence_resolutions/`, `state/themes.yaml`.
- 네트워크: 증거 실사의 `http_fetch`(편입 가능 테마의 증거 URL), 텔레그램.
- 하위 프로세스: `claude` CLI(`make_provider("claude_code")` — 판별 `run_research`, 그리고 증거 트리아지 `l3.evidence_triage.run_triage` 의 기본 제공자). `shutil.which("claude")` 가 없으면 판별을 건너뛴다.
- env: `MSA_TELEGRAM_TOKEN`·`MSA_TELEGRAM_CHAT_ID`(`deliver(use_env=True)`).
- 시계: `datetime.now()`(로컬, `started_at`), `date.today()`(`_asof_str` 기본, 수급 신선도).

변환과 쓰기 순서 (`write=True`)
1. scan 실패 → 나머지 단계 `skipped`, `state/runs/<asof>/daily-report.md`·`daily-run.json` 만 쓰고 종료(exit 1).
2. select: 스코어보드 상위 K + `--themes` + 오늘 편입 가능 논지 테마.
3. picks: 테마별 격리.
4. diff: 직전 기준을 읽지 못하면 `baseline_broken` 을 남기고 diff 를 내지 않는다.
5. check: `positions.yaml` 이 있으면 `run_cadence_check(mode="daily", write, send)` → `state/checks/<asof>/…` + `alerts.json`(+ `send` 일 때 텔레그램).
6. digest: **1차** `state/daily/<asof>/digest.md`·`report.txt`·`digest.json`.
7. research: 판별 대상이 있으면 `write_scan_snapshot` → `state/scans/<데이터 기준일>/`. L3 가 그 스캔을 읽는지 확인한 뒤 `claude_code` 로 테마를 차례로 판별하고, 첫 편입 가능에서 멈춘다 → `state/theses/<date>/`. 새 판정이 있으면 **2차** 다이제스트 쓰기.
8. audit: 편입 가능 테마의 증거를 실사하고 트리아지를 돌린다. 결과가 있으면 **3차** `digest.json` 쓰기.
9. balance → regime → stock_notes → triage → risk → scan_all → sector 를 붙이고 **4차** `digest.md`·`report.txt`·`triage.csv`·`digest.json` 을 쓴다.
10. readme: `REPO_ROOT/README.md` 의 마커 블록을 교체한다(`readme_block.update_readme`).
11. send: `build_digest_alert` → `deliver([alert], state/daily/<asof>/)`.
12. 단계 표를 `state/runs/<asof>/`.

원자성·멱등성: 같은 `state/daily/<asof>/` 를 최대 네 번 덮어쓴다. 모두 직접 `write_text` 이므로 중간에 죽으면 그 시점의 부분 다이제스트(예: triage·sector 블록이 없는 `digest.json`)가 남는다. 다음 날 diff 는 `themes` 만 읽으므로 기준으로는 쓸 수 있다. 같은 날 재실행하면 파일은 덮어써지지만, 판별(L3 호출)·실사(네트워크)·텔레그램은 다시 일어난다. 판별은 `unjudged_above_best` 가 이미 판별한 테마를 빼므로 자연히 줄어든다.

## 불변식·규칙

- §4: 종목은 L4 결정론 명단이다. 판별(L3)은 테마 단위로만 돌고 명단을 만들지 않는다.
- §2: 소표본 강등·잘린 개수·`baseline_broken`·picks 실패·실사 실패 테마·레짐 부재(계수 1.0 이라는 사실)를 산출물과 단계 표에 센다. `--no-write` 면 판별을 부르지 않는다(결과를 버리지 않으려고).
- §7·§8: 다이제스트 머리와 꼬리, 알림 머리와 꼬리에 `HONESTY_HEADER` 를 붙인다. triage 는 "읽는 순서" 이지 수익률 순서가 아니라고 표에 적는다.
- 텔레그램: `send` 하나가 이 실행의 모든 발신(다이제스트 + 점검 알림)을 정한다. `write=False` 면 보내지 않는다. env 두 개가 없으면 `not_configured`.
- CLAUDE.md "`msa research` 는 한 번에 하나씩": 이 함수 안의 판별은 순차지만, 같은 시각에 사람이 돌린 `msa research` 와의 경합은 막지 않는다.

## 심층 리뷰

1. **버그 의심(운영) · VERIFIED** — `readme` 단계가 매일 `skipped` 다. `_update_readme` 의 기본 경로 `path = readme or (REPO_ROOT / "README.md")` 에 마커가 없다. `decaa58` 이 블록을 `docs/guide.md` 로 옮긴 뒤 `update_readme` 가 `MarkerMissing` 을 던지고, 이 함수는 그것을 `StepResult("readme", "skipped", str(e))` 로 받는다. 실패가 아니라 skipped 로 분류되어 단계 표에서 눈에 띄지 않는다. CLAUDE.md 운영 절의 README 자동 갱신과 커밋 규약은 사실과 다르다. 마커가 없는 것은 설정 오류이므로 `failed` 로 올리는 편이 §2 에 맞다.
2. **위험 · VERIFIED** — triage 이후 블록이 격리되지 않는다. scan·picks·check·research·audit 는 `try` 로 감싸 "다이제스트를 죽이지 않는다" 를 지키지만, `_balance_block` 의 두 번째 루프(`doc = balance_mod.read(root, theme)` — 첫 루프는 `try` 안인데 이 줄은 밖이다), `build_triage_block`(→ `resolutions.effective`, 손으로 고친 대장에 모르는 키가 있으면 `TypeError`), `_risk_block` 의 `risk_mod.review`, `_sector_block`(`sector_mod.evaluate`), `render_triage_csv`, `build_digest_alert`(문구 위반) 는 감싸지 않았다. 여기서 예외가 나면 `run_daily` 가 통째로 올라가고 (a) `_write_daily_run` 이 불리지 않아 그날 단계 표가 없다, (b) README·텔레그램 단계가 돌지 않는다, (c) `digest.json` 은 3차 상태로 남는다. `cli_guard` 는 `MsaError` 만 다루므로 cron 로그에는 트레이스백만 남는다.
3. **위험 · VERIFIED** — 모듈 docstring 이 실제 동작과 다르다. 머리말은 "LLM 은 부르지 않는다 — 전 단계가 결정론이다 (`CLAUDE.md` §4)" 라고 적는데, `research` 단계는 `make_provider("claude_code", …)` 로 L3 를 돌리고, `audit` 단계의 `run_triage` 도 기본 제공자 `claude_code` 를 부른다. docs/09 §4 끝의 구현 노트("LLM 도 부르지 않는다")도 같은 낡은 문장이다(§1.1 에만 2026-11-19 정정이 있다). 일간 실행이 구독 CLI 와 네트워크를 쓴다는 사실은 운영(cron PATH, 속도 제한, 실행 시간) 판단에 직접 영향을 준다.
4. **위험 · VERIFIED** — 판별 단계의 부분 실패가 `ok` 로 보고된다. `"failed" if err and not done else "ok"` 이므로, 한 테마를 판별한 뒤 다음 테마에서 제공자 오류가 나면 상태는 `ok` 이고 사유 문자열 끝에만 "중단: …" 이 붙는다. 단계 표를 상태 열로 거르는 사람이나 기계는 이 실패를 놓친다.
5. **위험 · SUSPECTED** — 텔레그램 길이 상한이 보장되지 않는다. `build_digest_alert` 의 축소 루프는 종목 1개, 테마 3개, 새 항목 0개까지 줄이고 끝난다. 그래도 4000자를 넘으면(테마 머리·고지·범례·보유 점검 problems 목록이 길 때) 그대로 반환하고, Telegram 4096자 한도를 넘으면 발신이 `failed` 가 된다. 마지막 단계에서 남은 줄을 자르고 그 수를 적는 안전장치가 없다.
6. **위험 · VERIFIED** — 증거 실사가 같은 파일을 두 번 읽는다. `res = audit_thesis(read_thesis_yaml(path), http_fetch)` 다음에 `thesis = read_thesis_yaml(path)` 를 한 번 더 한다. 그 사이 같은 테마의 판별이 끝나 파일이 바뀌면(동시 실행) 실사한 증거 목록과 트리아지에 넘긴 증거 목록이 서로 다른 버전일 수 있다. 한 번 읽은 객체를 재사용하면 된다.
7. **개선 · VERIFIED** — 시계가 섞여 있다. `asof_s` 기본값은 로컬 `date.today()`, 수급 신선도는 `date.today()`, README 블록 제목도 `date.today()`, 스토어 신선도는 미 동부 세션이다. 과거 `--asof` 로 다시 돌리면 수급 "N일 지남" 이 실행일 기준으로 계산된다.
8. **좋은 점 · VERIFIED** — 직전 기준 다이제스트가 깨졌을 때 "첫 실행 — 전부 신규" 로 둔갑시키지 않는다(`baseline_broken`, `diff` 단계 `failed`). 판별에 쓰는 스캔이 L3 가 실제로 읽을 스캔과 같은지 `latest_scan_dir` 에 물어 확인하고, 다르면 판별을 거부한다.
9. **좋은 점 · VERIFIED** — `send` 가 점검 알림까지 지배하고(`run_cadence_check(..., send=send)`), `write=False` 면 `deliver` 를 부르지 않으며 그 사실을 `notes` 에 적는다. 단계 표를 `state/daily/` 가 아니라 `state/runs/` 에 써서 다음 날 diff 기준을 흔들지 않는다.

## 테스트

- `tests/test_pipeline_daily.py` — 첫 실행·diff·순위 이동, no-write, picks 격리, scan 실패 exit 1, check 조건부·실패 격리, send 의 not_configured·write 요구·무발신, 알림 문구·길이, 깨진 기준, 소표본 강등, 인자 검증, CLI, 실데이터 스모크(`data` 마커), 편입 불가 표기, listing 접기, 저장소 README 미접촉, asof 클램프, 판별 대상 선정 4종, `docs/guide.md` 단계 목록, triage 블록·CSV·절, `_scan_pools`, NEW 표시, 판별 전 스캔 저장·다른 스캔이면 거부, no-write 시 LLM 미호출, 실사 전부 실패 → failed, 단계 표.
- 간접: `tests/test_sector_gates.py`, `tests/test_l2_regime.py`, `tests/test_l35_balance.py`, `tests/test_l4_analyst.py`.
- 빈 곳: (1) 실제 `README.md` 에 마커가 없을 때 단계가 skipped 로 넘어가는 것을 고정하는 테스트(현재 테스트는 항상 `readme=` 로 임시 파일을 준다). (2) triage 이후 블록의 예외가 실행 전체를 죽이는 경로. (3) 축소 루프를 다 돌고도 4000자를 넘는 알림. (4) 판별 부분 실패의 상태값.
