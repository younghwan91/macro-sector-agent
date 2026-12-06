# AUDIT_MASTER — 전수 정적 코드 감사 (2026-12-07)

> **지위:** 정적 감사다. 코드를 실행하지 않았다(사용자 지시 — 같은 머신에서 여러 에이전트가 돌아 로컬에서 pytest·린터·
> 인터프리터를 돌리지 않는다). 버그·보안(감사 A)과 성능·데드 코드(감사 B)는 서브 에이전트가 Read·grep 으로 읽었고,
> 아키텍처 매핑(감사 C → `ARCHITECTURE.md`)에서 나온 코드–문서 불일치도 여기 합쳤다.
> **High 4건은 통합하면서 해당 줄을 직접 다시 읽어 확인했다.** Medium·Low 는 감사 에이전트가 `VERIFIED`/`SUSPECTED` 로
> 표시한 그대로이며 다시 확인하지 않았다. 줄 번호는 `main` @ `da73876` 기준이다.

## 1. 요약

| 등급 | 건수 | 처리 |
|---|---|---|
| Critical | 0 | — |
| High | 4 | PR `fix/audit-critical-high` 에서 전부 반영 |
| Medium | 11 (버그·보안) + 4 (성능) | `ROADMAP.md` · 이슈 |
| Low | 13 (버그·보안) + 6 (성능) + 데드 코드 4 | `ROADMAP.md` |

판정 상수(`msa.basis.FILTER_CONSTANTS`)의 값, 짧게 읽으면 예외(§2), 저널 append-only(§6) 같은 **설계 결정은 결함으로 세지
않았다**(`CLAUDE.md`).

## 2. High — 직접 확인함

| # | 위치 | 무엇이 문제인가 | 실패 시나리오 |
|---|---|---|---|
| H1 | `src/msa/cli.py:70-74` · `src/msa/data/fred.py:232-233` · `src/msa/vendor/telegram.py:92` | 루트 로거가 INFO 이고 httpx 0.28 은 요청 URL 전체를 INFO 로 남긴다. FRED 키는 쿼리에, 텔레그램 토큰은 경로에 있다 | `msa run daily --send` 나 FRED 캐시 미스가 `...?api_key=<키>` · `bot<토큰>` 을 터미널과 cron 로그(`state/logs/*.log`)에 평문으로 남긴다. 로그는 이슈·채팅에 붙여 넣기 쉽다 |
| H2 | `src/msa/ops/check.py:351-352`, `:411` | 포지션 점검이 마지막 종가의 **날짜를 보지 않는다** | 스토어는 2026-09-10 에서 멈췄다. 오늘(12월) 점검이 9월 종가로 Tier-2 스탑을 "미발동" 이라고 판정하고, 리포트·알림은 오늘 날짜를 단다 |
| H3 | `src/msa/pipeline/daily.py:1514` | 일일 실행의 README 단계가 `README.md` 의 `<!-- MSA:LATEST -->` 블록을 쓰는데, 그 블록은 decaa58(2026-11-24 README 재구성)에서 `docs/guide.md` 로 옮겨졌다 | 그 뒤 매일 `readme` 단계가 `skipped`(마커 없음)로 끝난다. 사용자가 2026-08-25 에 지시한 "오늘의 결론" 블록이 2주 가까이 갱신되지 않았다. 감사 C 발견 |
| H4 | `.gitignore:4` | **공개 저장소**인데 `.env.*`, `credentials.json`, `state/positions.yaml` 이 무시되지 않는다 | `git add -A` 한 번에 보유 종목·체결가가 공개된다. 감사 A 는 Low(아직 파일 없음)로 매겼지만, 되돌릴 수 없는 공개라 High 로 올렸다 |

### 고친 모양 (PR `fix/audit-critical-high`)

H1 — 로깅 설정 한 곳에서 httpx·httpcore 를 WARNING 으로:

```diff
 def _setup_logging(verbose: bool) -> None:
     root = logging.getLogger()
     if not root.handlers:
         logging.basicConfig(...)
     elif verbose:
         root.setLevel(logging.DEBUG)
+    for name in ("httpx", "httpcore"):
+        logging.getLogger(name).setLevel(logging.WARNING)
```

H2 — 마지막 종가가 기준일보다 오래됐으면 문제로 적는다(판정은 그대로 하되 몇 일자 가격인지 숨기지 않는다):

```diff
     s = prices.closes(pos.ticker, asof)
     close = float(s.iloc[-1]) if not s.empty else None
     problems: list[str] = []
+    last_px = s.index[-1].date() if not s.empty else None
+    if last_px is not None and (asof - last_px).days > PRICE_STALE_DAYS:
+        problems.append(f"{pos.ticker}: 최종 종가 {last_px} — 기준일 {asof} 보다 ... 가격 기반 판정은 {last_px} 기준")
```

H3 — 기본 대상 파일을 블록이 실제로 있는 `docs/guide.md` 로:

```diff
-    path = readme or (REPO_ROOT / "README.md")
+    path = readme or (REPO_ROOT / "docs" / "guide.md")
```

H4:

```diff
 .env
+.env.*
+!.env.example
+credentials.json
+state/positions.yaml
```

## 3. Medium·Low — 목록

자세한 근거(인용·실패 시나리오·diff)는 부록 A·B 의 같은 번호에 있다.

| 등급 | # | 위치 | 한 줄 |
|---|---|---|---|
| Medium | A-M1 | `src/msa/ops/check.py:92`, `:432` | 러너 트레일링 고점이 400일 가격 창에서 잘린다 |
| Medium | A-M2 | `src/msa/ops/check.py:182-186` | DSL `drawdown_from_high` 가 선언한 창보다 짧은 이력으로 조용히 계산된다 |
| Medium | A-M3 | `src/msa/ops/check.py:98-108` | Sharadar 스토어에서 ETF 티커 DSL 이 조용히 manual 이 된다 (SUSPECTED) |
| Medium | A-M4 | `src/msa/ops/journal.py:745`, `:673` | 같은 날 `--suffix` 저널 항목이 원본보다 앞에 정렬된다 |
| Medium | A-M5 | `src/msa/io.py:97`, `:112` · `src/msa/ops/resolutions.py:101` · `src/msa/vendor/scheduler.py:64` | 사람 대장·상태 파일 쓰기가 원자적이지 않다 |
| Medium | A-M6 | `src/msa/l1/physical.py:102`, `:153-155` | FRED CSV·L1 캐시를 제자리에 써서 잘린 캐시가 계속 쓰인다 |
| Medium | A-M7 | `src/msa/pipeline/daily.py:1269` · `src/msa/l2/regime.py:131-134` | 트리아지 R 계수가 `asof` 와 나이를 무시하고 최신 레짐 파일을 쓴다 |
| Medium | A-M8 | `src/msa/l3/providers.py:438` | Anthropic SDK 예외가 감싸지지 않아 종료코드 3 계약이 깨진다 |
| Medium | A-M9 | `src/msa/l3/claude_code.py:267-306` | 프롬프트 전체를 argv 로 넘긴다 (Windows 32K 한도, SUSPECTED) |
| Medium | A-M10 | `src/msa/l4/features.py:545` | 참조 시계열 저점이 0 이하이면 `math.log` 가 터진다 (SUSPECTED) |
| Medium | A-M11 | `src/msa/pipeline/run.py:1283-1286` · `src/msa/cli.py:1361` | 텔레그램 전송이 실패해도 폴링 성공으로 기록한다 |
| Medium | B-P1 | `src/msa/l4/features.py:810` · `src/msa/data/store.py:300` | `store_end()` 가 백테스트에서 약 3.4만 번 `max(date)` 전체 스캔 |
| Medium | B-P2 | `src/msa/l4/features.py:727` | SPY 거래일 달력을 `build_features` 마다 다시 읽는다 |
| Medium | B-P3 | `src/msa/l3/evidence_audit.py:513-516` | 4MB 상한을 다운로드가 끝난 뒤에 적용한다 |
| Medium | B-P4 | `src/msa/data/edgar.py:315-345` | 사실 조회가 개념 목록 전체를 매번 훑는다 (대량 적재 전 색인 필요) |
| Low | A-L2 | `.github/workflows/commit-identity.yml:88` | 커밋 범위를 못 풀면 신원 검사가 통과로 끝난다 |
| Low | A-L3 | `.claude/hooks/journal-guard.sh:5` | 저널 가드가 파싱 실패 시 통과, Bash 경로는 막지 않는다 |
| Low | A-L4 | `src/msa/ops/journal.py:748-751` | front matter 를 못 읽는 저널을 세지 않고 건너뛴다 |
| Low | A-L5 | `src/msa/ops/journal.py:690-712` | 쓰기 경쟁과 고아 스냅샷 |
| Low | A-L6 | `src/msa/l3/pipeline.py:680-696` | 재실행이 기각이 아니어도 `rejections-pending` 의 옛 행이 남는다 |
| Low | A-L7 | `src/msa/ops/ingest.py:589`, `:600` · `src/msa/cli.py:1666` | `rejections.yaml`·`watchlist.yaml` 읽고-고쳐-쓰기에 잠금이 없다 |
| Low | A-L8 | `src/msa/data/fred.py:231-237` | FRED 재시도·백오프 없음, 전송 오류를 감싸지 않는다 |
| Low | A-L9 | `src/msa/data/edgar.py:630-640` | SEC 429·5xx 백오프 없음 (아직 CLI 에 연결 전) |
| Low | A-L10 | `src/msa/data/edgar.py:403-405` | 통화가 섞인 발행사의 `non_usd` 표시가 사라진다 |
| Low | A-L11 | `src/msa/data/edgar.py:529-532` | 같은 날 같은 수의 두 주식 클래스가 set 으로 합쳐진다 (SUSPECTED) |
| Low | A-L12 | `src/msa/l4/features.py:754` | 종가 0 이면 RS 가 `inf` (SUSPECTED) |
| Low | A-L13 | `src/msa/l3/evidence_audit.py:513-516` | 증거 URL 실사: 전체 마감 시간 없음, 내부 호스트도 연다 |
| Low | A-L14 | `src/msa/l4/backtest.py:400-406`, `:487-488` | `jobs<=1` 이면 워커 초기화가 부모에서 돌아 환경을 바꾼다 |
| Low | B | 부록 B "Performance" 의 Low 6건 | `run_picks` 재적재, 커버리지 질의, 지문 재해시 등 |
| Low | B | 부록 B "Dead code" | `vendor/taa_signals.py` 2개, `vendor/telegram.py` 3개, `l35/analyst.schema_json`, `pipeline/__init__` 재수출 7개 |

### 코드–문서 불일치 (감사 C, `ARCHITECTURE.md` §8)

`docs/00` §3 과 `pipeline/daily.py` 머리말은 일일 실행이 LLM 을 부르지 않는다고 적지만 `research`·`audit` 단계는 LLM 을 쓴다.
`docs/08` §1 의 yfinance 폴백은 코드에 없다. `msa doctor` 에 `MSA_SEC_USER_AGENT` 점검이 없다(`docs/28` §3 약속).
`docs/cli-reference.md` 에 빠진 명령·옵션이 있다. 전체는 `ARCHITECTURE.md` §8.

## 4. 패치 로드맵

1. **High 4건** — PR `fix/audit-critical-high` (회귀 테스트 포함).
2. **Medium** — 데이터 신뢰성(M5·M6 원자적 쓰기, M7 레짐 `asof`) → 운영(M8·M11 오류 계약, M4 저널 정렬) → 성능(B-P1·B-P2) 순.
   우선순위별 이슈는 `ROADMAP.md`.
3. **Low·데드 코드** — `ROADMAP.md` 에 묶어 둔다.

---

## 부록 A — 감사 A 원문 (버그·보안)

## Audit A — Bug & Security (macro-sector-agent, branch docs/audit-and-architecture, 2026-12-07)

Scope: `src/msa/**`, `scripts/`, `Makefile`, `.github/workflows/`, `.gitignore`, `.claude/hooks/`.
Method: read-only (Read/grep). No interpreter, test or lint was run. Line numbers are from the
working tree at the time of reading.

Design decisions respected and **not** reported: `basis.FILTER_CONSTANTS` values, raise-on-short-read
(§2), journal append-only (§6), L4 composite being observational, `fillna(0)` + renormalised weights
in `l1/scoreboard._weighted_score` / `l4/axes.score` (declared and flagged with `*_partial`).

Already-guarded paths I checked and dropped (no finding): negative / zero EBITDA and mcap in
`l4/features.fundamental_features` (469–473), NaN ADV in L5 C4 (`optimize.py:342` lists it),
`block_bootstrap_mean` n < 2L (`l1/backtest.py:484`), NaN `red_flags` / `survival_unjudged` typing in
the digest (`daily.py:139–156`), temp sandbox cleanup in `pipeline/run.py:704/1359`, demo env restore
(`demo.py:280–295`), the `dilution_3y` zero/NaN guard, and the RS-cache / ETF-cache / L4 panel
atomic writes (`features.py:778`, `store.py:714`, `backtest.py:391`).

Severity counts: Critical 0 · High 2 · Medium 11 · Low 14 (27 findings).

---

### H1 — FRED API key and Telegram bot token are written to logs by httpx INFO logging
- Severity: **High** (CWE-532). By the rubric this is "secret exposure" and borderline Critical; I
  rate it High because the logs stay on the machine and `state/logs/` is gitignored.
- Confidence: **VERIFIED**
- Code:
  - `src/msa/cli.py:70-74`: `logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, ...)`
    sets the root logger to INFO for every command (via `_main` callback, `cli.py:115-117`).
  - `src/msa/data/fred.py:232-233`: `params.update(api_key=self.api_key, file_type="json")` / `r = self._client.get(path, params=params)`, so the key is in the query string.
  - `src/msa/vendor/telegram.py:92`: `url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"`, so the token is in the path.
  - httpx 0.28.1 (`uv.lock:402-403`), `.venv/.../httpx/_client.py:1025-1028`:
    `logger.info('HTTP Request: %s %s "%s %d %s"', request.method, request.url, ...)`. The full URL
    is logged with its query string.
  - `src/msa/ops/scheduler.py:172-173`: cron lines append stdout and stderr to `state/logs/<cadence>.log`.
- Evidence: `state/logs/daily.log` already holds 226 `HTTP Request:` lines (I counted them and did not print them; they are
  evidence-audit and api.anthropic.com URLs today). The mechanism is active in production logs.
- Failure scenario: `msa run daily --send` with `MSA_TELEGRAM_*` set, or any scan/picks that fetches a
  missing FRED series (`physical.load_fred_series` → `fetch_fred_to_cache`), writes
  `.../bot<TOKEN>/sendMessage` or `...?api_key=<KEY>` in plain text to the terminal and to the
  ever-growing cron log. Anyone who can read the log can take over the bot, and the logs are often pasted into issues or chats.
- Fix (one line, in the single logging setup):
```diff
 def _setup_logging(verbose: bool) -> None:
     root = logging.getLogger()
     if not root.handlers:
         logging.basicConfig(...)
     elif verbose:
         root.setLevel(logging.DEBUG)
+    # httpx logs full request URLs at INFO; FRED keys and the Telegram token live in URLs.
+    for name in ("httpx", "httpcore"):
+        logging.getLogger(name).setLevel(logging.WARNING)
```
  Add a test that runs `FredClient._get` through a `MockTransport` with caplog at INFO and asserts the key
  is absent from the captured records.

### H2 — `msa check` and the daily holdings check judge stops on stale prices while reporting "as of today"
- Severity: **High** (silently wrong investment-relevant output on the default path, given that the store is
  frozen at 2026-09-10 per CLAUDE.md)
- Confidence: **VERIFIED** (the path is latent: `state/positions.yaml` does not exist yet)
- Code:
  - `src/msa/cli.py:1325` `asof_d = asof_or_today(asof)`; `pipeline/run.py:542-544` `_asof_str(None)` → `date.today()`.
  - `src/msa/ops/check.py:352` `close = float(s.iloc[-1]) if not s.empty else None`. Nothing compares
    `s.index[-1]` with `asof`. `run_check` (660-722) has no freshness guard and the rendered report
    carries no price date.
  - `check.py:411` `tier2_hit = close is not None and close <= stop`; `check.py:414-420` time stop uses
    the real `asof` while prices are from September.
- Failure scenario: with an open position, the 2026-12-07 daily run evaluates Tier-2 stops, ladders,
  TP and invalidation DSL against the 2026-09-10 close. A stop breached in October is reported as
  not hit, and the time stop advances on today's calendar. The report is dated 2026-12-07 and the Telegram alert
  goes out under that date. The digest elsewhere notes the store's reference date, but the check report does not.
- Fix:
```diff
 def check_position(...):
     s = prices.closes(pos.ticker, asof)
     close = float(s.iloc[-1]) if not s.empty else None
     problems: list[str] = []
+    last_px = s.index[-1].date() if not s.empty else None
+    if last_px is not None and last_px < last_possible_us_session_on_or_before(asof):
+        problems.append(f"{pos.ticker}: 최종 종가 {last_px} < 기준일 {asof} — 가격 기반 판정은 {last_px} 기준")
```
  Also put `last_px` into `PositionCheck` / `report.render()` and the alert facts. (A tolerance of
  one session via `dates.last_possible_us_session` avoids holiday false alarms.)

---

### M1 — The runner trailing stop's peak is capped at a 400-day price window
- Severity: Medium · Confidence: **VERIFIED**
- `src/msa/ops/check.py:92` `def __init__(self, store, lookback_days: int = 400)`; `:102` `start = end - timedelta(days=self.lookback_days)`;
  `:432` `since = s.loc[pd.Timestamp(pos.opened_at) :]`; `:433` `peak = float(since.max())`.
- Scenario: a position opened 2025-06 (horizon up to `horizon_months[1]`, which can be 24-36 months)
  that peaked in 2025-08. The 2026-12 check sees only prices since 2025-11, so `peak` is the lower
  post-window high and `close <= peak*(1-0.25)` fires late or never.
- Fix: in `run_check`, size the lookback from the oldest open position.
```diff
-    prefetch = getattr(prices, "prefetch", None)
+    if isinstance(prices, StorePriceSource) and todo:
+        oldest = min(p.opened_at for p, _ in todo)
+        prices.lookback_days = max(prices.lookback_days, (asof - oldest).days + 7)
+    prefetch = getattr(prices, "prefetch", None)
```

### M2 — DSL `drawdown_from_high` silently uses a shorter window than declared
- Severity: Medium · Confidence: **VERIFIED**
- `src/msa/ops/check.py:182-186` `lb = int(check.get("lookback_days", 252))` / `w = s.tail(lb)` / `hi = float(w.max())`,
  with no length check, unlike `price_below` / `price_above` (`:171-172`, which return "평가 불가").
- Scenario: a thesis invalidation `drawdown_from_high {lookback_days: 504}`. The source holds at most about 275
  sessions (400 calendar days, see M1), or a recent IPO holds 90. The "2-year high" drawdown is computed on a shorter
  window, so the invalidation can fire or not fire wrongly, with no note (§2).
- Fix:
```diff
         w = s.tail(lb)
+        if len(w) < lb:
+            return None, f"{ticker} 이력 {len(w)}일 < {lb}일 — 평가 불가"
```

### M3 — DSL checks on ETF tickers become "manual" on the Sharadar store
- Severity: Medium · Confidence: SUSPECTED (depends on whether the store's `prices` holds ETFs)
- `src/msa/ops/check.py:98-108` reads only `store.prices(...)`. `data/store.py:333-343` says ETFs
  may be absent from `prices` ("SPY 가 0행") and `close_series` falls back to the bulk zip; StorePriceSource
  does not. The module's own example (`check.py:21`) is `ticker: URA`.
- Scenario: `price_below URA 70 63d` → empty series → `_eval_check` returns `None` → `_judge` marks it
  `manual` (`check.py:225-226`). A machine invalidation silently becomes a human item.
- Fix: in `StorePriceSource.closes`, when the memo is empty and `t in ETF_IN_STORE`, use
  `self.store.close_series(t, start, end)`.

### M4 — Same-day journal entries with `--suffix` sort *before* the original, so the wrong one becomes "latest"
- Severity: Medium · Confidence: **VERIFIED** (ASCII ordering: `-` 0x2D < `.` 0x2E)
- `src/msa/ops/journal.py:650` filename `f"{date}-{theme}-{tag}{tail}.md"`; `:745` `for p in sorted(jdir.glob("*.md"))`;
  `ops/check.py:203-204` takes the last check entry per theme as current state; `journal.py:673`
  `list_snapshots` → `prev[-1]` (`:701`) and `thesis_drift` (`:765`) use the same ordering.
- Scenario: `2026-09-01-uranium-check.md` then a human re-check `2026-09-01-uranium-check-rerun.md`
  ("같은 날 같은 종류가 둘이면 접미사", `cli.py:1389`). The sorted order is `check-rerun.md`, `check.md`, so the
  older entry wins and `msa check` re-derives prior trigger and invalidation states from a superseded entry.
  `-10` also sorts before `-2`.
- Fix: sort by `(front_matter.date, mtime-independent sequence)`. The simplest fix is to sort by the filename with
  `.md` stripped and the suffix as a secondary key.
```diff
-    for p in sorted(jdir.glob("*.md")):
+    def _key(p: Path) -> tuple[str, int, str]:
+        stem = p.name.removesuffix(".md")
+        return (stem[:10], 0 if not _has_suffix(stem) else 1, stem)  # original first, suffixed after
+    for p in sorted(jdir.glob("*.md"), key=_key):
```
  (or store an explicit `seq` in front matter). The same key applies to `list_snapshots`.

### M5 — Non-atomic writes to human ledgers and state files (crash leaves truncated YAML/JSON)
- Severity: Medium · Confidence: **VERIFIED**
- `src/msa/io.py:97` and `:112` `p.write_text(...)` (used by `save_positions` `state_files.py:274`,
  `save_watchlist` `:330`, `save_rejections` `:443`); `ops/resolutions.py:101`
  (`evidence_resolutions`, "journal/ 과 같은 무게"); `vendor/scheduler.py:64` (`last_run.json`);
  `ops/journal.py:711-712`.
- Scenario: Ctrl-C, OOM or a power loss during `msa ops ingest-theses` → `rejections.yaml` is truncated →
  the next `load_rejections` raises, or a YAML list cut at a row boundary *parses* with fewer rows. Then
  `check_rejections_append_only` compares against the truncated "previous" and accepts it. Rows vanish silently (§2).
  For `last_run.json`, `_load` swallows the `JSONDecodeError` (`scheduler.py:51-53`) → lookback falls back to 1 day.
- Fix (one helper, used by `dump_json`/`dump_yaml` and the direct `write_text` sites above):
```diff
+def _atomic_write_text(p: Path, text: str) -> None:
+    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
+    tmp.write_text(text, encoding="utf-8")
+    os.replace(tmp, p)
 def dump_json(path, obj):
-    p.write_text(json.dumps(...), encoding="utf-8")
+    _atomic_write_text(p, json.dumps(...))
```
  `msa ops reproduce` compares bytes; the content is unchanged.

### M6 — Caches written in place: a truncated FRED CSV is reused forever as a shorter series
- Severity: Medium · Confidence: **VERIFIED** (code path) / probability low
- `src/msa/l1/physical.py:102` `pd.DataFrame(...).to_csv(cache, index=False)`; `:153-155`
  `cached = read_fred_cache(symbol); if cached is not None: return _ok(...)` never refreshes;
  `read_date_value_csv` (`:63-74`) accepts any non-empty prefix. L1 caches `l1/scan.py:197-199,224`
  and `l1/panel.py:127-128` are also written in place. The meta-last ordering protects first builds,
  but `--force` rebuilds over an existing meta, and two concurrent `msa scan` runs (cron and manual) write the
  same paths.
- Scenario: the CPI cache write is interrupted → a 600-row CSV that stops in 1990 → every later scan uses a
  truncated CPI with note "cache CPIAUCSL.csv". `dd_real` and real deflation are silently wrong until someone runs
  `msa data fred --force`.
- Fix: the tmp + `os.replace` pattern already used in `l4/features.py:776-779` and `data/store.py:713-715`,
  applied to `write_fred_cache`, `ThemePanel.save` and `load_or_build_fund/indicators`.

### M7 — Triage R coefficient uses the newest regime file regardless of `asof` or age
- Severity: Medium · Confidence: **VERIFIED**
- `src/msa/pipeline/daily.py:1269` `doc = regime_mod.latest(paths().regime)`; `src/msa/l2/regime.py:131-134`
  `files = sorted(root.glob("*.yaml"))` → `files[-1]`. There is no asof filter and no staleness bound. `cli.py:849`
  `wk = week or f"{iso.year}-W{iso.week:02d}"` accepts a free-form `--week`, so a non-padded `2026-W9` sorts after `W35`.
- Scenario: (a) today the only file is `2026-W35.yaml`. The 2026-12-07 digest applies a 14-week-old macro
  regime as if current. (b) `msa run daily --asof 2026-08-20` uses W35, which postdates asof (look-ahead).
- Fix:
```diff
-def latest(root: Path) -> dict[str, Any] | None:
+def latest(root: Path, asof: date | None = None, max_age_weeks: int | None = None) -> dict[str, Any] | None:
     files = sorted(root.glob("*.yaml"))
+    if asof is not None:
+        cur = f"{asof.isocalendar().year}-W{asof.isocalendar().week:02d}"
+        files = [f for f in files if f.stem <= cur]
```
  Validate `week` with `^\d{4}-W\d{2}$` in `validate()`. Report the age in the digest note, and how much age is allowed is
  a declared constant (§1), not a tuned one.

### M8 — `AnthropicProvider` lets SDK exceptions escape, which breaks the exit-code-3 contract
- Severity: Medium · Confidence: **VERIFIED**
- `src/msa/l3/providers.py:438` `resp = client.messages.create(**kwargs)` is unwrapped. `cli.py:956-958` maps only
  `ProviderError` → exit 3, and `cli_guard` (`cli.py:87-91`) only `MsaError`.
- Scenario: `msa research X --provider anthropic` hits `anthropic.RateLimitError` / `APIConnectionError`
  (after the SDK's own retries). The user gets a traceback with exit 1, which CLAUDE.md says means input refused, so
  operators and scripts treat a transient error as permanent. The same applies to
  `evidence_triage`'s direct path, though that one is caught at `:459`.
- Fix:
```diff
-        resp = client.messages.create(**kwargs)
+        try:
+            resp = client.messages.create(**kwargs)
+        except Exception as e:  # anthropic.APIError family
+            raise ProviderError(f"{request.role}: Anthropic API 오류 — {type(e).__name__}: {e}") from e
```

### M9 — `ClaudeCodeProvider` passes the whole prompt on argv and does not wrap `OSError`
- Severity: Medium · Confidence: SUSPECTED (size-dependent)
- `src/msa/l3/claude_code.py:267-270` `argv = [self.binary, "-p", prompt, ...]`, `:284-285`
  `--append-system-prompt request.system`; `:293-306` only catches `subprocess.TimeoutExpired`.
- Scenario: the referee prompt embeds the three role outputs plus the merged evidence plus the schema. The fixtures in
  `state/fixtures/*/` are about 45-55 KB of role output. On Windows (a target, see `quickstart-windows` CI) `CreateProcess` caps
  the command line at 32,767 chars, and the npm `claude.cmd` shim goes through cmd.exe (8,191 chars, and newlines
  break arguments). On Linux one argv string is capped at 128 KiB. Past these limits `OSError`
  (`E2BIG` / `WinError 206`) escapes as a traceback (exit 1, not 3), after supply, catalyst and bear have already
  spent minutes.
- Fix: feed the prompt on stdin and wrap OS errors.
```diff
-        argv = [self.binary, "-p", prompt, "--output-format", "json", ...]
+        argv = [self.binary, "-p", "--output-format", "json", ...]
 ...
-            proc = subprocess.run(argv, capture_output=True, text=True, timeout=..., ...)
+            proc = subprocess.run(argv, input=prompt, capture_output=True, text=True, timeout=..., ...)
         except subprocess.TimeoutExpired as e:
             raise ProviderError(...) from e
+        except OSError as e:
+            raise ProviderError(f"{request.role}: claude CLI 실행 실패 — {e}") from e
```

### M10 — `price_beta_hist` crashes on a reference series with a zero or negative trough
- Severity: Medium · Confidence: SUSPECTED (latent: the manual CSVs are not present yet)
- `src/msa/l4/features.py:536-545` `t0 = s.idxmin()` … `dlogp = math.log(float(s.loc[t1]) / float(s.loc[t0]))`.
- Scenario: `state/themes.yaml` declares `US_OFFICE_NET_ABSORPTION_SF` (net absorption is negative in
  2020-24) and `EIA_US_*_ADDITIONS_MW` (monthly zeros). Once the manual CSV is added, `ZeroDivisionError` or
  `ValueError: math domain error` kills `build_features` for that theme. `msa picks` crashes and
  daily records a picks error for the theme instead of "beta n/a".
- Fix:
```diff
     t0 = pd.Timestamp(s.idxmin())
+    if float(s.loc[t0]) <= 0:
+        info["reason"] = f"참조 시계열 저점 {float(s.loc[t0])} ≤ 0 — log 가격 변화 정의 불가"
+        return pd.Series(dtype=float), info
```

### M11 — `msa check` marks the poll successful even when no alert reached Telegram
- Severity: Medium · Confidence: **VERIFIED**
- `src/msa/pipeline/run.py:1283-1286` `dres = deliver(...)` … `if write: tracker.mark_polled()`;
  `cli.py:1346-1362` do the same. `deliver` returns `PARTIAL`/`FAILED` (`alerts.py:323+`) but this is not checked.
  `vendor/scheduler.py:14-15` states the contract: record a time only on success.
- Scenario: the Telegram API is down during the daily check, so alerts.json is written and nothing is sent, but
  `last_run.json` advances. The next run's lookback is 1 day and the "그 사이 발동" banner never appears.
  The invalidation alert exists only in a file nobody opens.
- Fix: `if write and dres.status not in (DeliveryStatus.FAILED, DeliveryStatus.PARTIAL): tracker.mark_polled()`.

---

### L1 — `.gitignore` misses `.env.*` and the private `state/positions.yaml` in a PUBLIC repo
- Low · **VERIFIED** (`git check-ignore`: `.env.local`, `.env.production`, `credentials.json`,
  `state/positions.yaml`, `state/watchlist.yaml` are all NOT ignored; `gh repo view` → PUBLIC).
- `.gitignore:4` has only `.env`. Holdings (share counts, fill prices) would be published by a `git add -A`.
  If committing positions is intended (like `journal/`), state that in `.gitignore`. Otherwise:
```diff
 .env
+.env.*
+!.env.example
+state/positions.yaml
```

### L2 — The commit-identity guard fails open when `git log` cannot resolve the range
- Low · **VERIFIED** (logic). This repo has 289 commits, so the root-commit case is not hit today.
- `.github/workflows/commit-identity.yml:88` `done < <(git log ... "$RANGE" 2>/dev/null || true)`;
  `:67` `RANGE="$(git rev-list -n 50 sha | tail -1)^..sha"`. On a branch with fewer than 50 commits `root^` is invalid.
  The `|| RANGE=` on an assignment never triggers.
- Scenario: any range error means zero commits are checked and the job prints "✅ 커밋 신원 이상 없음".
- Fix: drop `2>/dev/null || true` and use `git rev-list --max-count=50 sha` piped to `git log --stdin --no-walk`. Fail if the
  range is invalid.

### L3 — The journal guard hook covers only Edit/Write and fails open on parse errors
- Low · **VERIFIED**
- `.claude/hooks/journal-guard.sh:5` `path=$(python3 -c '...json.load(sys.stdin)...')` under `set -e`. If
  python3 is missing or the JSON is bad, the exit code is 1 (non-blocking), not 2. `Bash` (`sed -i journal/...`, `rm`) and
  `NotebookEdit` (`notebook_path`) are not covered. Fix: `|| exit 2` after the python call, and register the
  hook for Bash with a `journal/` regex on the command.

### L4 — `load_entries` silently skips journal files whose front matter does not parse
- Low · **VERIFIED** · `src/msa/ops/journal.py:748-751` `except ValueError: continue`.
- A malformed check entry disappears from `prior_statuses_by_theme` and calibration (`ops/calibration.py`)
  with no count (§2). Fix: collect the skipped names and return or log them as WARNING with the count.

### L5 — `write_record` has a TOCTOU and can leave a snapshot orphan that blocks retry
- Low · **VERIFIED** · `src/msa/ops/journal.py:690` `if md_path.exists()` … `:711` snapshot
  `write_text` … `:712` md `write_text`.
- If the md write fails after the snapshot is written, a retry raises `JournalImmutable` on the orphan snapshot.
  Two concurrent writers can both pass `exists()` and overwrite. Fix: open both with `"x"` mode, md first
  or roll back the snapshot on failure.

### L6 — `rejections-pending.yaml` keeps a stale row when a re-run of the theme is no longer rejected
- Low · **VERIFIED** · `src/msa/l3/pipeline.py:680-696`. The theme's old row is filtered out only inside
  `if res.gate.status == "rejected"`. The docstring says "같은 테마 재실행은 덮어쓴다". No code
  consumes the file today (ingest reads thesis files), so the impact is a misleading human artefact.
  Fix: move the load/filter outside the `if` and rewrite the file, or delete it when it is empty.

### L7 — No lock on read-modify-write of `rejections.yaml` / `watchlist.yaml` across commands
- Low · **VERIFIED** · `ops/ingest.py:589,600` and `cli.py:1666` load → modify → save without
  `io.dir_lock` (which `l3/pipeline.py:661` uses for the same kind of file).
- Concurrent `msa ops ingest-theses` and `msa ops rejections-update` (cron overlap) mean the last writer drops the
  other's new rows; `check_rejections_append_only` compares against the stale "previous". Fix: wrap load+save in
  `with dir_lock(path.parent, ".rejections.lock")`.

### L8 — The FRED client has no retry/backoff and does not wrap transport errors
- Low · **VERIFIED** · `src/msa/data/fred.py:231-237`. httpx `ConnectError`/`ReadTimeout` escape as non-`FredError`,
  so `measure_all` (`:319-322`, catches only `FredError`) aborts on the first transient error with a traceback.
  Fix: `except httpx.HTTPError as e: raise FredError(f"FRED {path}: {type(e).__name__}") from e` plus a
  small bounded retry on 429/5xx. Do not echo the URL, because it contains the key.

### L9 — `EdgarClient` has no backoff on 429/403 or 5xx, and transport/JSON errors escape (latent; not wired to a CLI yet)
- Low · **VERIFIED** · `src/msa/data/edgar.py:630-640`. SEC throttles with 403/429. A bulk load dies on
  the first throttle, and `r.json()` on an HTML error page raises `JSONDecodeError`. Fix: retry 429/5xx with
  backoff (respect `Retry-After`), and wrap `httpx.HTTPError` / `ValueError` in `EdgarError`.

### L10 — EDGAR: a mixed-currency filer builds silent partial rows (`non_usd` flag dropped)
- Low · **VERIFIED** · `src/msa/data/edgar.py:312-313` sets `other_currency`; `:403-405` copies it to
  `report.non_usd` **only** when `by_concept` is empty. A filer reporting mostly in CAD/EUR with a few USD
  concepts yields rows with mostly NULL key fields and `non_usd=False`. Fix: always
  `report.non_usd = facts.other_currency`.

### L11 — EDGAR: cover share count deduplicates equal class counts via a set
- Low · SUSPECTED (rare data shape) · `src/msa/data/edgar.py:529-532`
  `cover = {(x.end, x.val) ...}; return float(sum(v for _, v in cover))`. Two share classes with
  identical counts on the same date collapse to one, so `sharesbas` is undercounted by one class. Fix: key on
  the fact identity (keep a list filtered by `accn`, dedupe on `(end, val, frame/segment)` if available).

### L12 — `universe_rs` lets `inf` through on a zero close
- Low · SUSPECTED (needs a zero close in `prices`; ZCMD and SXTC had mcap 0 per `features.py:466`)
  · `src/msa/l4/features.py:754` `rs = rs + wt * (w[d0] / w[dk] - 1)`; `:755` `return rs.dropna()`
  keeps `inf`, which ranks at the top (`rs_rating` 99) and feeds the M axis and `stage2`. Fix:
  `w = w.where(w > 0)` before the loop, or `rs.replace([np.inf, -np.inf], np.nan).dropna()`.

### L13 — Evidence fetch: size cap applied after full download, no total deadline, any host reachable
- Low · **VERIFIED** · `src/msa/l3/evidence_audit.py:513-516`
  `c.get(url, ...)` then `r.text[:MAX_BYTES]`. The whole body is buffered first. `timeout=15` is per read,
  so a slow-drip server holds a worker indefinitely. URLs come from LLM output built on web results,
  so they are prompt-injectable: `http://127.0.0.1:…`/`169.254.169.254` are fetched with redirects. The GET-only impact is
  small, but cheap to close. Fix: `c.stream("GET", ...)` with a byte counter, an overall deadline,
  and reject non-public IPs and non-http(s) schemes before fetching.

### L14 — L4 backtest `jobs<=1` initialises the worker in the parent: env mutated, Store never closed
- Low · **VERIFIED** · `src/msa/l4/backtest.py:487-488` calls `_worker_init(...)` in-process; `:400-406`
  `os.environ["MSA_STATE"] = state_dir` and `_W["store"] = Store(db_path)` are never restored or closed. Today
  `state_dir == paths().state` (callers `backtest.py:1798`, `structures.py:1233`), so the value is
  unchanged, but it leaks into tests (env not under monkeypatch) and holds a read-only DuckDB handle for
  the life of the process. Fix: in the serial branch, build store/themes/membership locally and close the store in
  `finally`. Do not touch `os.environ`.

---

## 부록 B — 감사 B 원문 (성능·데드 코드)

## Audit B: Performance and Dead Code, macro-sector-agent (2026-12-07)

Scope: `src/msa` (92 files, about 38.8k lines), plus `tests/`, `scripts/`, `Makefile`, `docs/` and `pyproject.toml` for reference checks.
Method: Read plus targeted `grep` only. Nothing was executed, so every timing below is an estimate from code and docs. None of it was measured.
Data sizes come from `docs/08-data-contract.md` §2: `prices` 45,663,901 rows and 20,931 tickers; `fundamentals` 655,000 rows; `tickers` 43,919 rows; `actions` 665,817 rows.
Run sizes: `state/themes.yaml` has 134 themes. The L4 backtest grid starts at `GRID_START = 1998-01-31` (`l4/backtest.py:123`), which gives about 343 month-ends. So the L4 backtest makes about 100+ themes × 343 ≈ 34k `build_features` calls.

### Summary

Overall the code is already well tuned:
- DuckDB aggregates are batched: one panel SQL, `arg_max` monthly closes, and the RS universe read as a 5-date slice.
- The results are cached by fingerprint.
- The per-ticker loops run on numpy slices (`price_features`, `vcp_index_matrix`, `_spearman_rows`).
- Evidence fetches run in a thread pool.
- The L4 backtest runs in a process pool.

I found no Critical or High items. What remains is per-call fixed overhead that grows with the backtest's 34k `build_features` calls, one I/O cap that does not actually cap anything, and a quadratic lookup in the new EDGAR converter, which is not wired in yet.

| # | Sev | Where | Summary | Conf |
|---|---|---|---|---|
| P1 | Medium | `src/msa/l4/features.py:810` + `src/msa/data/store.py:300-303` | `store_end()` runs `max(date)` over 45.7M rows on every `build_features` call: about 34k times in the L4 backtest and once per theme in daily/monthly picks | VERIFIED call pattern, SUSPECTED cost |
| P2 | Medium | `src/msa/l4/features.py:727-734` | The SPY calendar is re-queried on every `build_features` call. It could be read once per `Store` and sliced | VERIFIED pattern, SUSPECTED cost |
| P3 | Medium | `src/msa/l3/evidence_audit.py:513-516` | `MAX_BYTES` is applied after the whole body has been downloaded and decoded. A large PDF or filing is still read fully into memory | VERIFIED |
| P4 | Medium | `src/msa/data/edgar.py:315-345` | `_Facts._known`/`duration` scan a concept's whole fact list on every (quarter, field, concept) lookup, which is about O(Q·F·Fc) per company. Not wired in yet, but it will dominate a bulk ingest | SUSPECTED |
| P5 | Low | `src/msa/l4/picks.py:263-270` (callers `pipeline/daily.py:1607`, `pipeline/run.py:1126`) | `run_picks` re-opens `Store`, reloads `themes.yaml`, re-reads 44k `tickers` and re-assigns membership for every selected theme | VERIFIED |
| P6 | Low | `src/msa/l1/scan.py:114` | The coverage gate runs `latest_mcap()` (a full-table `arg_max` group-by over 45.7M rows) on every scan, before and outside the fingerprint cache | VERIFIED pattern, SUSPECTED cost |
| P7 | Low | `src/msa/l4/backtest.py:1181-1185` | IC, indicator-IC and filter frames are computed for the 1M horizon and then dropped (`keep = set(horizons)`), so about 25% of that block is wasted. Each theme also does a boolean mask over the whole panel | VERIFIED |
| P8 | Low | `src/msa/l4/features.py:810-899` (via `l4/backtest.py:352-354`) | Each theme-month re-reads 11 years of `fundamentals` plus a `distinct ticker` query. These could be read once per theme and sliced by `datekey <= asof` | VERIFIED pattern |
| P9 | Low | `src/msa/io.py:189-210` | `code_fingerprint` re-reads and re-hashes the module source on every call, including about 34k calls from `universe_rs_cached` in the backtest | VERIFIED |
| P10 | Low | `src/msa/pipeline/daily.py:1168,1175` | The same thesis YAML is parsed twice per eligible theme | VERIFIED |
| D1 | Low | `src/msa/vendor/taa_signals.py:20,37` | `to_monthly` and `sma_ratio` are never referenced | VERIFIED |
| D2 | Low | `src/msa/vendor/telegram.py:52,127,132` | `Notifier` (Protocol), `TelegramNotifier.send_sync` and `ConsoleNotifier` are never referenced | VERIFIED |
| D3 | Low | `src/msa/l35/analyst.py:238` | `schema_json()` (a debug helper) is never referenced | VERIFIED |
| D4 | Low | `src/msa/pipeline/__init__.py:13-31` | The package re-exports 7 names that nobody imports from `msa.pipeline`. The eager import also pulls `pipeline.run → l5.run → l5.optimize → cvxpy` into `msa assemble` | VERIFIED (consumers), SUSPECTED (import cost) |
| T1 | info | see the test-only table below | 20 symbols are referenced only by tests, 3 of them already flagged in `docs/16` #24 | VERIFIED |
| Deps | — | `pyproject.toml` | All 10 runtime dependencies have import sites. No unused dependencies | VERIFIED |
| Imports | — | — | All `TYPE_CHECKING` imports and `ops/thesis.py` re-exports are used. Nothing beyond D4 | VERIFIED |

---

### Performance

#### P1 — Medium — `store_end()` full-column aggregate on every `build_features` call

`src/msa/data/store.py:300-303`
```python
    def store_end(self) -> date | None:
        """`prices` 의 최종일 — 스캔·피처의 기본 기준일. 행이 없으면 None."""
        v = self.scalar("select max(date) from prices")
```
`src/msa/l4/features.py:810`
```python
    se = store.store_end()
```
- **Why it matters.** In the L4 backtest, `theme_panel` (`l4/backtest.py:352-354`) calls `build_features` once per (theme, month). That is about 100+ themes × 343 months ≈ 34k calls. Each call runs `max(date)` over the 45.7M-row `prices` table, and the answer cannot change: the `Store` connection is `read_only=True` (`store.py:192`) and the store has been frozen since 2026-09-10 (CLAUDE.md).
  - At an assumed 20–50 ms per unfiltered column aggregate, that is about 11–28 CPU-minutes, spread across ≤14 workers.
  - In `msa run daily`/`monthly` the same query runs once per selected theme (P5) and again in `build_panel` (`l1/panel.py:316`) and in `l1/fundamentals.py:354`.
  - I have not checked whether DuckDB answers this from row-group statistics. If it does, the cost is only the round-trip, hence SUSPECTED.
- **Fix.** Memoize per connection. This is safe because the connection is read-only.
```diff
--- a/src/msa/data/store.py
+++ b/src/msa/data/store.py
@@ class Store.__init__
         self._con = duckdb.connect(str(self.path), read_only=True)
         self._columns: dict[str, list[str]] = {}
+        self._store_end: tuple[date | None] | None = None  # 읽기 전용 연결 — 수명 동안 불변
         self._verify_schema()
@@
     def store_end(self) -> date | None:
         """`prices` 의 최종일 — 스캔·피처의 기본 기준일. 행이 없으면 None."""
-        v = self.scalar("select max(date) from prices")
-        return None if v is None else _as_date(v)
+        if self._store_end is None:
+            v = self.scalar("select max(date) from prices")
+            self._store_end = (None if v is None else _as_date(v),)
+        return self._store_end[0]
```
- **Confidence.** The call pattern is VERIFIED. The per-call cost is SUSPECTED.

#### P2 — Medium — SPY calendar re-queried per `build_features`

`src/msa/l4/features.py:727-734`
```python
def _trading_dates(store: Store, asof: pd.Timestamp) -> pd.DatetimeIndex:
    """SPY 달력 — asof 이전 430일 창. 200일 미만이면 달력이 아니다 (조용히 진행하지 않는다)."""
    spy = store.close_series(
        "SPY", start=(asof - pd.Timedelta(days=PRICE_LOOKBACK_DAYS)).date(), end=asof.date()
    )
```
- **Why it matters.** This runs about 34k `ticker='SPY' and date between …` queries per L4 backtest, plus another 343 in `prewarm_rs_cache` (`l4/backtest.py:437-439`).
  - The full SPY history is about 7.2k rows, which is tiny. Reading it once per `Store` and slicing it per `asof` gives the same rows. `close_series` already filters with `date >= start and date <= end`.
  - Without row-group pruning on `ticker`, each query scans the ticker column (45.7M values).
- **Fix.** Memoize the full series on the `Store`, then slice.
```diff
--- a/src/msa/l4/features.py
+++ b/src/msa/l4/features.py
@@
 def _trading_dates(store: Store, asof: pd.Timestamp) -> pd.DatetimeIndex:
-    spy = store.close_series(
-        "SPY", start=(asof - pd.Timedelta(days=PRICE_LOOKBACK_DAYS)).date(), end=asof.date()
-    )
+    full = store.close_series_cached("SPY")  # 전 구간 한 번 — 읽기 전용 연결이라 불변
+    spy = full.loc[asof - pd.Timedelta(days=PRICE_LOOKBACK_DAYS) : asof]
```
`Store.close_series_cached(ticker)` would be a dict memo around `close_series(ticker)`, written the same way as P1.
- **Caveat.** The bulk-fallback path (`_etf_close_from_bulk`) also filters by date. Slicing the memoized full series gives the same result.
- **Confidence.** The pattern is VERIFIED. The cost is SUSPECTED.

#### P3 — Medium — `MAX_BYTES` does not cap the download

`src/msa/l3/evidence_audit.py:513-516`
```python
            with httpx.Client(follow_redirects=True, timeout=timeout_s) as c:
                r = c.get(url, headers=headers)
            if r.status_code == 200:
                return r.text[:MAX_BYTES]
```
- **Why it matters.**
  - The comment above `MAX_BYTES` (line 478, "상한이 없으면 큰 문서 하나가 실사 전체를 붙잡는다") says the cap keeps one big document from holding up the audit. It does not do that. `c.get` buffers the whole body, and `r.text` decodes all of it, before the slice.
  - The `timeout=15` is per network operation, not a total deadline, so a steadily streaming 100 MB annual-report PDF downloads in full.
  - 8 such downloads run in parallel (`MAX_WORKERS = 8`), so memory can spike to several hundred MB during `msa run daily`'s audit step. Each byte is also held twice, once as bytes and once as str.
- **Fix.** Stream, and stop at the cap.
```diff
-            with httpx.Client(follow_redirects=True, timeout=timeout_s) as c:
-                r = c.get(url, headers=headers)
-            if r.status_code == 200:
-                return r.text[:MAX_BYTES]
-            last = f"HTTP {r.status_code}"
-            if r.status_code not in RETRY_STATUSES:
-                break
+            with httpx.Client(follow_redirects=True, timeout=timeout_s) as c, c.stream(
+                "GET", url, headers=headers
+            ) as r:
+                if r.status_code == 200:
+                    buf = bytearray()
+                    for chunk in r.iter_bytes():
+                        buf += chunk
+                        if len(buf) >= MAX_BYTES:
+                            break
+                    enc = r.encoding or "utf-8"
+                    return bytes(buf[:MAX_BYTES]).decode(enc, errors="replace")
+                status = r.status_code
+            last = f"HTTP {status}"
+            if status not in RETRY_STATUSES:
+                break
```
- **Semantics note.** The cap moves from 4M characters to 4M bytes. To keep the cut-off point close, set `MAX_BYTES` a little higher, or keep the char slice after decoding.
- **Confidence.** VERIFIED from the code. The memory figure is an estimate.

#### P4 — Medium (latent) — EDGAR converter: linear scans inside nested loops

`src/msa/data/edgar.py:315-317, 327-345`
```python
    def _known(self, name: str, asof: date | None) -> list[_Fact]:
        """`asof` 까지 공시된 사실만 — 사슬은 그 시점에 있던 개념 중에서 고른다."""
        return [x for x in self.by_concept.get(name, ()) if asof is None or x.filed <= asof]
...
    def duration(self, name: str, end: date, asof: date | None) -> _Value | None:
        fs = [x for x in self._known(name, asof) if x.start is not None]
        ...
        for start in cumulative:
            cur = _first_filed(x for x in fs if x.end == end and x.start == start)
            prev = _first_filed(
                x for x in fs if x.start == start and lo <= (end - x.end).days <= hi
            )
```
- **Why it matters.**
  - `quarterly_fundamentals` makes `_quarter_row` calls for each of about Q=70 quarters (`edgar.py:399-432`).
  - Each `_quarter_row` evaluates about 25 `FIELDS` plus the balance-sheet chains (`edgar.py:470-500`). That happens twice when the value is unknown at `datekey`, with `asof=None`.
  - Every concept lookup rebuilds a filtered copy of all of that concept's facts. A concept has Fc ≈ 200–600 facts for a long-lived filer, because each 10-Q/10-K repeats the prior periods. The cumulative branch then scans the list again for each candidate start.
  - Rough total: 70 × ~60 lookups × ~3 scans × ~400 ≈ 5M Python comparisons per large company, about 2–5 s. At ~6k companies that is several CPU-hours for a full ingest.
- **Status.** The module is not wired in yet. Only `tests/test_edgar.py` and `scripts/trim_companyfacts.py` import it (P2-2 is in progress, commit 8f89fe2). It becomes the bottleneck as soon as an ingest loop over `EdgarClient.companyfacts` lands.
- **Fix.** Index the facts by `(concept, end)` once in `_Facts.__init__`. Each lookup then touches only that period's facts. The PIT filter `filed <= asof` and `_first_filed` ordering stay the same.
```diff
@@ class _Facts:
     def __init__(self, payload: Mapping[str, Any]) -> None:
         self.by_concept: dict[str, list[_Fact]] = {}
+        self._by_end: dict[tuple[str, date], list[_Fact]] = {}
@@ (after the loop)
+        for name, fs in self.by_concept.items():
+            for f in fs:
+                self._by_end.setdefault((name, f.end), []).append(f)
@@
     def instant(self, name: str, end: date, asof: date | None) -> _Value | None:
-        f = _first_filed(x for x in self._known(name, asof) if x.start is None and x.end == end)
+        f = _first_filed(
+            x for x in self._by_end.get((name, end), ())
+            if x.start is None and (asof is None or x.filed <= asof)
+        )
```
`duration` gets the same rewrite. Its `prev` search (`end - x.end` in [80, 100] days) can use `_by_end` for the 2–3 candidate quarter ends in that window, or a per-concept list sorted by `end` with `bisect`.
- **Confidence.** SUSPECTED. This is complexity analysis only; I did not profile it.

#### P5 — Low — `run_picks` repeats its setup for each theme

`src/msa/l4/picks.py:263-270`
```python
    themes = load_themes(themes_path)
    theme = themes.get(theme_id)
    with Store(p.duckdb) as store:
        membership = membership_from_store(store, themes)
        ...
        fs = build_features(
```
- **Callers.** `pipeline/daily.py:1607-1609` (`for th in sel.selected: … run_picks(th, …)`) and `pipeline/run.py:1126-1128`.
- **What repeats per theme** (K ≈ 8–15 themes, since K plus every eligible theme is added):
  - opening the DuckDB file and running `_verify_schema`
  - parsing the YAML
  - `store.meta()`
  - `tickers_meta` (43,919 rows) and `assign_members`
  - P1 and P2
- **Cost.** Probably 0.2–0.5 s per theme, so a few seconds per daily run.
- **Fix.** Add optional `store`, `themes` and `membership` keyword arguments. Open them once in the loop.
```diff
 def run_picks(
     theme_id: str,
     *,
+    store: Store | None = None,
+    themes: ThemeSet | None = None,
+    membership: Membership | None = None,
     ...
 ) -> PicksResult:
-    themes = load_themes(themes_path)
+    themes = themes or load_themes(themes_path)
```
The callers then do `with Store(p.duckdb) as st: ms = membership_from_store(st, ts); for th in …: run_picks(th, store=st, themes=ts, membership=ms, …)`.
- **Confidence.** VERIFIED.

#### P6 — Low — The coverage gate runs an uncached full-table aggregate on every scan

`src/msa/l1/scan.py:114`
```python
    mcap = store.latest_mcap()
```
`latest_mcap()` with no tickers runs `select ticker, arg_max(mcap, date) … group by ticker` over 45.7M rows (`store.py:318-322`). It runs on every `msa scan` and `msa run daily`, from `scan.py:248-249`, before `build_panel`'s fingerprint-cache check. Only live member tickers contribute (`uni["mcap"] = raw_mcap.fillna(0.0).where(uni["live"], 0.0)`), so about 2/3 of the 20.9k groups are computed and then discarded.
- **Fix, either of:**
  - (a) Pass `tickers=` the live member-category tickers. This is semantically identical, because the non-live ones are zeroed anyway.
  - (b) Memoize the result to `state/cache/latest_mcap_<store_end>.parquet`, the same way `universe_rs_cached` does. The store is frozen, so this becomes a one-off.
```diff
-    mcap = store.latest_mcap()
+    live = meta.loc[
+        meta["category"].isin(MEMBER_CATEGORIES) & (meta["is_delisted"].fillna("N") != "Y"),
+        "ticker",
+    ]
+    mcap = store.latest_mcap(live)
```
The `from msa.themes import …` line has to move above this.
- **Confidence.** The pattern is VERIFIED. The cost is SUSPECTED: one hash aggregate, probably 1–2 s.

#### P7 — Low — L4 backtest computes 1M IC and filter frames, then throws them away

`src/msa/l4/backtest.py:1181-1185`
```python
        sub = panel[panel["theme"] == t]
        # 1M 은 **스프레드에만** 쓴다 (PBO 입력, §6.3). IC·지표·필터는 3·6·12M 뿐이다 —
        ...
        f = theme_month_metrics(sub, fwd, horizons=hs)
        keep = set(horizons)
```
- **Wasted work.** `theme_month_metrics` (`:703-790`) computes, for every horizon in `hs = (1, 3, 6, 12)`:
  - 4 variant ICs
  - 15 indicator ICs
  - 3 gauges × 6 reason filter means

  For h=1 all of these are then dropped. Only the spread is kept. That is about 25% of the IC, indicator and filter work, plus the DataFrame construction.
- **The mask.** `panel[panel["theme"] == t]` compares strings across the whole panel for each theme. The panel is about 100 themes × 343 months × ~150 members ≈ 5M rows, so that is about 500M string comparisons in total. `panel.groupby("theme", sort=True)` would do it in one pass.
```diff
-    for i, t in enumerate(themes, 1):
-        sub = panel[panel["theme"] == t]
+    for i, (t, sub) in enumerate(panel.groupby("theme", sort=True), 1):
```
Then add an `ic_horizons` argument to `theme_month_metrics`, so the IC, indicator and filter loops skip `h not in ic_horizons` while the spread loop still covers `hs`.
- **Confidence.** VERIFIED. Seconds, not minutes, since the inner loops are already vectorized.

#### P8 — Low — Backtest re-reads 11 years of fundamentals for every month

`build_features` → `store.fundamentals(listed, …, start=asof-11y, end=asof)` (`l4/features.py:867-877`) and `_sf1_covered` (`:783-795`) run on each of the 343 months for each theme. Consecutive months share about 99% of the rows.
- **Fix.** Read each theme's fundamentals once inside `theme_panel`, with no `end` bound, and pass a pre-loaded frame into `build_features`, sliced with `fund[fund.datekey <= asof]`. This keeps PIT intact, because the slice is on `datekey`, as `CLAUDE.md` requires.
- **Effort.** This touches the `build_features` signature, so it is more invasive than P1 or P2. Do it only if profiling shows `fundamentals` I/O matters. The table has only 655k rows, so each query is probably cheap.
- **Confidence.** The pattern is VERIFIED. The benefit is SUSPECTED to be small.

#### P9 — Low — `code_fingerprint` re-reads the source every call

`src/msa/io.py:203-208`
```python
    for name in sorted(modules):
        spec = importlib.util.find_spec(name)
        ...
        h.update(Path(origin).read_bytes())
```
It is called from `universe_rs_cached` (`l4/features.py:771`) on every `build_features` call, so about 34k reads and sha256 hashes of a 931-line file in the backtest. That is a few seconds.
- **Fix.** Add `@functools.lru_cache(maxsize=None)` on `code_fingerprint`. The loaded code cannot change inside a process anyway, so a mid-run re-read gives no extra protection.
- **Confidence.** VERIFIED.

#### P10 — Low — Thesis YAML parsed twice

`src/msa/pipeline/daily.py:1168,1175`
```python
            res = audit_thesis(read_thesis_yaml(path), http_fetch)
        ...
        thesis = read_thesis_yaml(path)
```
```diff
-            res = audit_thesis(read_thesis_yaml(path), http_fetch)
+            thesis = read_thesis_yaml(path)
+            res = audit_thesis(thesis, http_fetch)
         ...
-        thesis = read_thesis_yaml(path)
```
- **Confidence.** VERIFIED. `audit_thesis` only reads its argument and does not mutate it (`evidence_audit.py:426-447`).

#### Checked and not findings

- **`iterrows` / `apply`.** Every hit runs over per-theme rankings (tens to hundreds of rows), scoreboards (≤134 themes) or report rendering: `l4/picks.py:423,569,597,773`, `pipeline/daily.py:316,380,1332`, `l1/scoreboard.py:253,329`, `l3/contracts.py:411` (capped at `top_n`), `cli.py:216`. They are negligible.
- **`dilution_3y` / `regression_features` / red-flag loops** (`l4/features.py:317,337,484`). These are per-ticker Python loops of about 100–500 tickers per call. In the backtest they add up (×34k calls), but each step is already a pre-grouped frame (`_by_ticker`). Vectorizing them would need care to keep `_row_near`'s ±tolerance semantics. I did not raise them as a finding.
- **The L1 panel, fundamentals SQL and `vcp_index_matrix`.** These are single DuckDB aggregates or already vectorized, and are fingerprint-cached. Since the store is frozen they effectively run once.
- **`msa research` sequential.** This is deliberate (CLAUDE.md), so not a finding.
- **`prefetch`.** It is already concurrent (`ThreadPoolExecutor`, 8 workers).
- **`triage._percentile`.** It is O(n²), but n is the number of picks (≤ a few hundred), so it is negligible.

---

### Dead code (no references anywhere)

Each symbol below was checked across `src/`, `tests/`, `scripts/`, `Makefile`, `pyproject.toml`, `docs/`, `CLAUDE.md` and `README.md`. I also checked typer registration (`@app.command` / `@app.callback`, where `_main` is the callback and so live), `basis.live_value` string lookups (no entry names these symbols), `__all__` and `importlib`.

#### D1 — `src/msa/vendor/taa_signals.py:20, 37`
```python
def to_monthly(daily: pd.DataFrame) -> pd.DataFrame:
...
def sma_ratio(monthly: pd.DataFrame, window: int = 13) -> pd.DataFrame:
```
The only consumer of this module is `l1/blocks.py:65` and `tests/test_l1_blocks.py:26`, and both import only `momentum_13612w`. The `docs/11-roadmap.md:98` mention is about the file, not these functions. There is a precedent: `vendor/telegram.py` already dropped unused upstream functions (`get_updates`, `me`) and says so in its header.
```diff
-def to_monthly(daily: pd.DataFrame) -> pd.DataFrame:
-    """일별 패널 → 월말 종가."""
-    return daily.resample("ME").last()
-
-
@@
-
-
-def sma_ratio(monthly: pd.DataFrame, window: int = 13) -> pd.DataFrame:
-    """현재가 / 직전 `window` 개월 평균. 1 보다 크면 상승 추세."""
-    return monthly / monthly.rolling(window, min_periods=window).mean()
```
Add one line to the module docstring, for example "`to_monthly`·`sma_ratio` 는 쓰지 않아 뺐다". VERIFIED.

#### D2 — `src/msa/vendor/telegram.py:52, 127, 132`
```python
class Notifier(Protocol):
...
    def send_sync(self, chat_id: str, text: str) -> bool:
...
class ConsoleNotifier:
```
- The only consumer is `ops/alerts.py:29,325-326`. It uses `TelegramNotifier`, `send_many_sync` and `telegram_config`, and types the notifier as its own `SyncNotifier` Protocol (`alerts.py:279`), not as `Notifier`.
- `send_sync`, `ConsoleNotifier` and `Notifier` have 0 references in `src`, `tests` or `docs`.
- Deleting `Notifier` makes `from typing import Protocol` (line 27) unused. Remove that too, or ruff F401 fails.
- The header bullet at line 13 ("`send_sync` · `send_many_sync` 래퍼를 더했다") needs to become "`send_many_sync` 래퍼".
```diff
-from typing import Protocol
@@
-class Notifier(Protocol):
-    """알림 채널. 텔레그램 외에 카카오 등을 붙일 때 이 모양을 지킨다."""
-
-    async def send(self, chat_id: str, text: str) -> bool: ...
-
-
@@
-    def send_sync(self, chat_id: str, text: str) -> bool:
-        """한 건짜리 `send_many_sync`."""
-        return self.send_many_sync(chat_id, [text])[0]
-
-
-class ConsoleNotifier:
-    """토큰 없이 워커를 돌려볼 때 쓰는 채널. 터미널에 찍기만 한다."""
-
-    def __init__(self) -> None:
-        self.sent: list[tuple[str, str]] = []
-
-    async def send(self, chat_id: str, text: str) -> bool:
-        self.sent.append((chat_id, text))
-        print(f"\n─── to {chat_id} ───\n{text}\n")
-        return True
```
VERIFIED.

#### D3 — `src/msa/l35/analyst.py:238`
```python
def schema_json() -> str:
    """프롬프트 디버깅용 — 스키마를 사람이 읽게."""
    return json.dumps(SCHEMA, ensure_ascii=False, indent=2)
```
0 references in `src`, `tests`, `scripts` or `docs`. `json` is used only here (line 240): line 134's `.json()` is a method on the provider result, not the module. So deleting this function also deletes `import json` (line 22).
```diff
-import json
@@
-
-
-def schema_json() -> str:
-    """프롬프트 디버깅용 — 스키마를 사람이 읽게."""
-    return json.dumps(SCHEMA, ensure_ascii=False, indent=2)
```
VERIFIED.

#### D4 — `src/msa/pipeline/__init__.py:13-31`: re-exports nobody uses
```python
from msa.pipeline.run import (
    MonthlyRunResult,
    RunReport,
    ...
)
__all__ = [...]
```
- Grepping for `from msa.pipeline import <name>` or `msa.pipeline.<name>` over all 7 names finds 0 hits in `src`, `tests`, `scripts` and `docs`. Every importer uses the submodule directly: `cli.py:1077,1151,1191,1256,1288`, `demo.py:318`, tests `from msa.pipeline import daily/run`.
- **Side effect.** `msa assemble` (`cli.py:1077`, `from msa.pipeline.assemble import …`) runs this `__init__` first. That eagerly imports `pipeline.run → l5.run → l5.optimize → cvxpy` (plus `l3.pipeline`, `l4.picks`, `ops.*`), even though `assemble.py` itself needs none of the L5 optimizer.
```diff
-from msa.pipeline.run import (
-    MonthlyRunResult,
-    RunReport,
-    StepResult,
-    WeeklyRunResult,
-    run_monthly,
-    run_quarterly,
-    run_weekly,
-)
-
-__all__ = [
-    "MonthlyRunResult",
-    "RunReport",
-    "StepResult",
-    "WeeklyRunResult",
-    "run_monthly",
-    "run_quarterly",
-    "run_weekly",
-]
```
Keep the docstring. Confidence: consumers VERIFIED, import-time cost SUSPECTED.

### Test-only symbols (keep, or decide deliberately)

These are referenced in `src` only by their definition, or by comments and docstrings, but tests import them. Many of them are test contracts on purpose, so they are not deletion candidates.

| Symbol | Where | Note |
|---|---|---|
| `SearchBudget.charge` | `l3/providers.py:245` | Already listed as a "죽은 표면" (dead surface) in `docs/16` #24 (2026-08-24) and still unwired. Only `remaining()` is used (`claude_code.py:329`, `providers.py:435`) |
| `SearchTool.search` (+2 impls) | `l3/providers.py:192,202,221` | Same `docs/16` #24. Both implementations raise `NotConfigured` |
| `CostLedger.total` | `l3/providers.py:275` | Same `docs/16` #24. Only `tests/test_l3_pipeline.py:288` uses it |
| `DictPriceSource` | `ops/check.py:71` | The docstring says "테스트·오프라인용" (for tests and offline use) |
| `panel_from_frames` | `l1/panel.py:392` | Synthetic-data path (`tests/_synth_l1.py`) |
| `FUND_COLUMNS` | `l1/fundamentals.py:58` | `tests/_synth_l1.py` |
| `axis1_verdict`, `vcp_index_score` | `l1/blocks.py:461,370` | Scalar reference versions of the vectorized `_verdicts` / `vcp_index_matrix`. The tests use them as an oracle |
| `spearman` | `l1/backtest.py:240` | Oracle for `_spearman_rows` |
| `L1_SCORE_FIELDS`, `REQUIRED_PROHIBITIONS` (l2/l4/l35 analyst) | `l3/contracts.py:44`; `l2/analyst.py:133`, `l4/analyst.py:132`, `l35/analyst.py:38` | Prompt-contract constants checked by the tests, by design |
| `MCAP_UNIT_ALREADY_APPLIED` | `data/store.py:61` | Documentation constant, by design (its comment says it is not applied) |
| `NOT_COMPUTABLE` | `vendor/redflags.py:37` | Documented in `docs/06:485` |
| `HARD_REASON_DATA` | `l4/axes.py:211` | |
| `SIX_KINDS` | `ops/alerts.py:47` | |
| `evidence_quality` | `triage.py:97` | |
| `last_month_end` | `dates.py:36` | |
| `save_positions` | `ops/state_files.py:273` | |
| `searchable_classes` | `sector.py:692` | Its docstring says it exists for the human search-space count |
| `Axis1Status.is_ok` | `status.py:29` | |
| `RunReport.statuses` | `pipeline/run.py:167` | |
| `RunTracker.run_once` | `vendor/scheduler.py:103` | |
| whole module `msa.data.edgar` | `data/edgar.py` | Imported only by `tests/test_edgar.py` and `scripts/trim_companyfacts.py`. This is the in-progress P2-2 work, not dead |

### Dependencies (`pyproject.toml`)

All runtime dependencies have import sites:

| Dependency | Import sites |
|---|---|
| duckdb | 3 files |
| pandas | 37 |
| numpy | 18 |
| pyyaml | 11 |
| typer | 1 (`cli.py`) |
| httpx | 4 |
| pyarrow | 2 (it is also the pandas parquet engine) |
| cvxpy | 1 (`l5/optimize.py`) |
| anthropic | 2 (lazy) |
| scipy | 3 |

The dev group is mypy, pytest and ruff, plus the stubs those tools need. **No unused dependencies.**

### Unused imports beyond ruff

- **`TYPE_CHECKING` blocks.** All are used:
  - `l3/evidence_triage.py:97` `LLMProvider` (line 381)
  - `l5/positions.py:60` `PortfolioResult` (line 196)
  - `l5/plan.py:19` `PortfolioResult`, `ThemeRow` (lines 69, 84, 175)
- **`ops/thesis.py:21-29` re-exports.** All are used, either internally or via `ops/journal.py:34-37`. `CONFIDENCE_PROVENANCE` is a pure re-export, and `ops.journal` consumes it.
- **Other.** Nothing beyond D4, plus the imports D2 and D3 orphan.

### Limits of this audit

- Without a call-graph tool, method-level dead code is hard to see when the method name is common (`render`, `rows`, `as_dict`). My sweep flagged any defined name with ≤8 occurrences in `src` whose non-definition references were all in comments or backticks.
- A name that is mentioned in a docstring without backticks would hide a dead symbol from that filter.
- None of the timings were measured. Before acting on P1, P2 and P6, time `select max(date) from prices` and one `close_series('SPY', …)` on the real store.
