# src/msa/ops/ingest.py

L3 라운드(`state/theses/<date>/*.thesis.yaml`)를 운영 파일로 옮긴다 (`msa ops ingest-theses`). 게이트 결과에 따라 처리 경로가 넷으로 갈린다: 기각 → 저널 기각 항목 + 기각 대장 행, contested → 관찰 목록, passed·편입 불가 → 관찰 목록, passed·편입 가능 → 진입 항목 **초안**.
파이프라인에서는 L3 와 운영 사이의 배선이다. 월간 `ingest` 단계(`pipeline/run._ingest_step`)와 CLI 가 부른다. 기계가 쓸 수 있는 것과 사람이 써야 하는 것의 경계가 이 모듈에서 정해진다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `DRAFT_PREFIX`, `HUMAN_FIELDS_ALWAYS` | 상수 | — | — | 내부, tests |
| `Ingested`, `IngestReport` | 결과 줄·보고서(`count`, `n_*`, `render`) | — | — | `pipeline/run.py`, `cli.py` |
| `ScoreboardView` | `rank(theme)`, `blocks(theme)`, `label` | — | — | 내부 |
| `load_scoreboard(scan_dir)` | `scoreboard.csv` 읽기 (없으면 `table=None`) | `ScoreboardView` | `pandas` 파싱 오류 | `ingest_round` |
| `resolve_scan_dir(thesis, explicit)` | `--scan` 또는 `inputs.scan_dir` 의 basename 을 `state/scans/` 에서 찾음 | `Path \| None` | — | `ingest_round` |
| `reject_record(thesis, *, asof, scoreboard_rank, scan)` | 기각 thesis → `RejectRecord` | `RejectRecord` | `KeyError`(theme_id 없음) | `ingest_round` |
| `rejection_from_record(rec, *, journal_path)` | → 대장 행 `Rejection` | `Rejection` | — | `ingest_round` |
| `watch_item(...)` | → `WatchItem` | `WatchItem` | — | `ingest_round` |
| `upsert_watch(items, new)` | 테마별 upsert (`added_at` 유지) | `(list, bool)` | — | `ingest_round` |
| `entry_draft(thesis, *, asof, scan, l1_blocks)` | 진입 초안 dict + 사람 몫 목록 | `(dict, list[str])` | — | `ingest_round` |
| `render_draft(d, todo)` | 주석 머리 + YAML | `str` | — | `ingest_round` |
| `ingest_round(theses_dir, *, asof, scan_dir, journal_dir, rejections_path, watchlist_path, write=True, thesis_paths=None)` | 라운드 적재 | `IngestReport` | `ImmutableRowChanged`, `StateFileError`, `OSError` 등 | `cli.py`(`ops_ingest_theses`), `pipeline/run.py`(`_ingest_step`) |

## 데이터 흐름

입력
- `theses_dir/*.thesis.yaml`(`msa.thesis.theses_in`) 또는 `thesis_paths` 로 지정한 파일들.
- `state/scans/<date>/scoreboard.csv`: 순위와 A..F 블록. `--scan` 을 주거나 thesis 의 `inputs.scan_dir` 로 찾는다.
- `state/rejections.yaml`, `state/watchlist.yaml`: 현재 대장과 관찰 목록.
- `journal/`: 같은 이름의 기각 항목이 이미 있는지만 본다.
- DuckDB·env·네트워크는 쓰지 않는다.

변환
1. 파일마다 `read_thesis_yaml`. 실패하면 `unreadable` 줄을 남기고 계속한다.
2. 순위: scoreboard → 없으면 `thesis.inputs.scoreboard_rank` (그 사실을 `missing_rank` 에 남김).
3. `rejected`: 대장에 `(theme, asof)` 가 있으면 `reject_skipped`. 순위가 없으면 `reject_blocked`. 아니면 `RejectRecord.validate()` → 대장 행을 `new_rows` 에 쌓고, 저널 쓰기는 `deferred` 로 미룬다.
4. `contested` / `passed`·불가: `upsert_watch`.
5. `passed`·가능: `theses_dir/journal-draft-<theme>.yaml` 을 바로 쓴다 (`write` 일 때).
6. 루프가 끝나면(`write`) `save_rejections([*ledger, *new_rows])` → `deferred` 순서대로 `write_record` → watch upsert 가 있었으면 `save_watchlist`.

출력: `journal/<asof>-<theme>-reject.md` + `.thesis.yaml`, `state/rejections.yaml`, `state/watchlist.yaml`, `state/theses/<date>/journal-draft-<theme>.yaml`.

원자성·멱등성
- 대장을 먼저 저장하고 저널을 나중에 쓰는 순서가 의도로 고정돼 있다 (대장 저장이 실패했는데 지울 수 없는 저널만 남는 사고를 막으려는 것).
- 대장의 멱등 키는 `(theme, asof)` 이고, `asof` 는 **적재 시점**에 호출자가 준 날짜다 (CLI 는 디렉터리 이름, 월간은 라운드 날짜).
- 모든 파일 쓰기가 원자적이지 않고 잠금도 없다 (아래 2·3번).

## 불변식·규칙

- §6: 기존 저널 파일은 건드리지 않는다. 같은 이름의 항목이 있으면 그 경로를 대장에 쓴다. `write_record` 가 덮어쓰기를 거부한다.
- §4: 진입 항목은 기계가 쓰지 않는다. 종목·비중은 사람 몫(`HUMAN_FIELDS_ALWAYS`)이다.
- §2: 읽지 못한 파일, enum 밖 상태, 순위 없음이 모두 `IngestReport.rows` 에 이름과 이유로 남는다. 초안의 모르는 값은 0 이 아니라 빈칸이다 (`l1_blocks: {}`).
- docs/09 §4 대장 불변성: `save_rejections` 가 기존 행 삭제·수정을 예외로 막는다.

## 심층 리뷰

1. **버그 의심 · VERIFIED** — 중간에 죽은 뒤 재실행하면 저널 항목이 영구히 빠진다. 순서가 `save_rejections(...)` → `for rec, ing in deferred: write_record(...)` 인데, 루프는 `JournalImmutable` 만 잡는다. 디스크 오류나 프로세스 종료처럼 다른 이유로 중간에 멈추면 대장에는 행이 있고 저널 파일은 없다. 다시 돌리면 `if key in ledger_keys:` 가 먼저 걸려 `reject_skipped` 가 되므로 **누락된 저널은 다시 쓰이지 않는다**. 대장의 `journal` 열은 존재하지 않는 파일을 가리킨 채 남는다. 재실행 시 "대장 행은 있는데 저널 파일이 없음" 을 점검해 다시 쓰는 경로가 필요하다.
2. **위험 · VERIFIED** — 사람이 고친 초안을 덮어쓴다. `if write: draft_path.write_text(render_draft(d, todo), encoding="utf-8")` 는 파일이 있는지 보지 않는다. 사람이 `state/theses/<date>/journal-draft-<theme>.yaml` 에 종목·사다리를 채우는 중에 같은 라운드를 다시 적재하면(월간 재실행, `--provider none` 의 `_located_jobs` 는 매달 같은 라운드 디렉터리를 다시 적재한다) 작업이 사라진다. 초안 파일은 gitignore(`state/theses/`)라 복구할 길도 없다.
3. **위험 · SUSPECTED** — 잠금 없는 read-modify-write. `load_watchlist` → 루프 → `save_watchlist` 사이에 다른 프로세스가 관찰 목록을 갱신하면 그 행이 조용히 사라진다. 대장은 `save_rejections` 가 저장 직전에 파일을 다시 읽고 삭제를 예외로 막으므로 시끄럽게 실패하지만, 관찰 목록에는 그런 대조가 없다. `msa.io.dir_lock` 이 바로 이 용도로 있는데 쓰이지 않는다.
4. **위험 · VERIFIED** — 멱등 키가 적재일이다. `key = (theme, asof.isoformat())` 이고 `rejected_at=rec.date=asof` 다. CLI 에 `--asof` 를 다르게 주거나 디렉터리 이름이 날짜가 아니어서 `date.today()` 로 떨어지면, 같은 기각이 다른 날짜로 대장과 저널에 **중복 적재**된다. `pipeline/run._located_jobs` 는 라운드 날짜를 쓰도록 막아 두었지만 CLI 경로는 사람이 주는 값에 달려 있다.
5. **개선 · VERIFIED** — 테마 식별자가 두 군데에서 온다. 대장 키와 보고서는 파일명(`theme_of(tp)`)을 쓰고, 레코드와 관찰 목록 행은 `thesis["theme_id"]` 를 쓴다. 둘이 다르면(파일 이름을 바꾼 경우 등) 멱등 검사와 실제 기록이 서로 다른 테마를 가리킨다.
6. **개선 · VERIFIED** — `resolve_scan_dir` 는 `Path(str(label)).name` 만 취해 현재 `state/scans/` 에서 찾는다. 다른 `MSA_STATE` 로 만든 라운드라도 같은 날짜 디렉터리가 있으면 그 스캔의 순위를 조용히 쓴다.
7. **좋은 점 · VERIFIED** — 순위가 없으면 기각 항목을 만들지 않고 `reject_blocked` 로 남긴다. thesis 쪽 순위로 대체할 때도 `missing_rank` 에 적는다. 초안의 L1 블록은 6개가 모두 있을 때만 채우고(`ScoreboardView.blocks`), 아니면 비워서 `EntryRecord` 가 거부하게 한다.
8. **좋은 점 · VERIFIED** — `write=False` 여도 `rec.validate()` 를 돌려 쓰기 직전에 거부될 것을 미리 보고한다.

## 테스트

- `tests/test_ops_ingest.py` — 기각 적재·멱등, 순위 없음 차단, thesis 순위 대체, 기존 대장 불변, contested upsert, 불가 사유, 초안이 채워지면 저널이 받음, 빈칸 유지, `l2_tailwind` 거부, 혼합 라운드, dry-run, `journal verify` 녹색, CLI.
- 간접: `tests/test_pipeline_run.py`(월간 ingest, 라운드 날짜 적재).
- 빈 곳: (1) 대장 저장 뒤 저널 쓰기 도중 실패 → 재실행 시 복구. (2) 기존 초안 덮어쓰기. (3) 파일명과 `theme_id` 불일치. (4) 관찰 목록 동시 갱신.
