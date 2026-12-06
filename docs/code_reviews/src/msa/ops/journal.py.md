# src/msa/ops/journal.py

결정 저널(`journal/`)의 쓰기·읽기·검증 모듈이다. 항목 6종(entry·check·add·tp·exit·reject)을 dataclass 로 받고 필수 필드가 비면 거부한다. 마크다운 + YAML front matter 로 렌더하고, thesis 스냅샷(`.thesis.yaml`)과 재실행 diff 를 남긴다. git 으로 append-only 를 검사하고 pre-commit 훅을 설치하는 기능도 여기 있다.
파이프라인에서는 운영 계층의 기록 장치다. 사람(`msa journal new --from`)과 기계(`ops/ingest.py` 의 기각 항목) 양쪽이 쓰고, 캘리브레이션·기각 대장·점검이 front matter 를 읽는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `BLOCKS`, `ENTRY_TYPES`, `EXIT_VIAS`, `CHECK_CADENCES`, `LADDER_STEPS` | 상수 | — | — | `ops/ingest.py`(BLOCKS), 내부 |
| `IncompleteEntry`, `JournalImmutable` | 예외 | — | — | `ops/ingest.py`, `cli.py` |
| `journal_dir(root=None)` | `<root>/journal` | `Path` | — | `cli.py`, `pipeline/run.py` |
| `StockPlan`, `StatusChange`, `Fill` | 하위 레코드 | — | — | 내부 |
| `EntryRecord`, `CheckRecord`, `AddRecord`, `TpRecord`, `ExitRecord`, `RejectRecord` | `validate()`, `render(...)`, `tag` | — | `IncompleteEntry` | `ops/ingest.py`(RejectRecord), `record_from_dict` |
| `entry_filename(rec, suffix="")` | `YYYY-MM-DD-<theme>-<tag>[-suffix].md` | `str` | — | `ops/ingest.py`, `write_record` |
| `list_snapshots(jdir, theme)` | 테마 스냅샷을 이름순으로 | `list[Path]` | — | `write_record`, `thesis_drift` |
| `load_snapshot(path)` | 스냅샷 dict | `dict` | `ThesisInvalid` | `ops/check.py`, 내부 |
| `Written` | `(markdown, thesis_snapshot, diff_text)` | — | — | `ops/ingest.py`, `cli.py` |
| `write_record(rec, jdir, *, suffix="")` | 검증 → 스냅샷 → md | `Written` | `IncompleteEntry`, `JournalImmutable`, `ThesisInvalid`, `OSError` | `cli.py`(`journal new`), `ops/ingest.py` |
| `read_front_matter(path)` | 첫 `---` 블록 | `dict` | `ValueError`, `yaml.YAMLError` | `load_entries` |
| `load_entries(jdir, type_=None)` | front matter 를 이름(=날짜)순으로 | `list[dict]` | `yaml.YAMLError` | `ops/check.py`, `ops/calibration.py`, `ops/rejections.py` |
| `thesis_drift(jdir, theme)` | 최근 두 스냅샷 diff | `str` | `ThesisInvalid` | `cli.py`(`journal diff`) |
| `Violation` | `(path, status)` + `render()` | — | — | `cli.py` |
| `verify_append_only(repo, *, rel="journal", staged_only=False)` | HEAD 대비 수정·삭제 | `list[Violation]` | `RuntimeError` | `cli.py`(`journal verify`), `scripts/journal-precommit.sh` 경유 |
| `install_hook(repo, *, force=False)` | `.git/hooks/pre-commit` 작성 | `Path` | `FileExistsError`, `RuntimeError` | `cli.py`(`journal install-hook`) |
| `record_from_dict(d)` | YAML dict → 레코드 | `JournalRecord` | `IncompleteEntry`, `ValueError`(날짜) | `cli.py` |
| `TEMPLATES` | 6종 YAML 템플릿 | — | — | `cli.py`(`journal template`) |

## 데이터 흐름

입력
- 사람이 쓴 YAML(`msa journal new --from f.yaml`) 또는 `ingest.reject_record` 가 만든 레코드.
- 기존 `journal/*.thesis.yaml`: 같은 테마의 직전 스냅샷(diff 용).
- git: `git -C repo rev-parse --verify -q HEAD`, `git diff --name-status --no-renames -M0 [--cached] HEAD -- journal`, `git rev-parse --git-common-dir`. `subprocess.run(..., check=False)` 를 쓰고 리스트 인자라 셸 해석이 없다.

변환 (`write_record`)
1. `rec.validate()`: 필수 필드 누락을 한 번에 나열해 거부한다 (`_thesis_problems` 는 `ops.thesis.validate_thesis`).
2. `md_path.exists()` 면 `JournalImmutable`.
3. thesis 가 있으면 스냅샷 경로를 정하고(있으면 거부), entry 가 아니면 직전 스냅샷과의 diff 를 렌더한다.
4. **스냅샷을 먼저**, 그다음 마크다운을 `write_text` 로 쓴다.

출력: `journal/<date>-<theme>-<tag>[-suffix].md`, `journal/<같은 이름>.thesis.yaml`, `.git/hooks/pre-commit`(설치할 때).

원자성·멱등성: 같은 이름이 있으면 거부하므로 재실행은 실패한다(의도된 비멱등). 쓰기는 원자적이지 않고, 존재 확인과 쓰기 사이에 배타 생성(`open(mode="x")`)을 쓰지 않는다.

## 불변식·규칙

- §6 append-only: (a) `write_record` 가 기존 파일 덮어쓰기를 거부하고, (b) `verify_append_only` 가 HEAD 에 있는 `journal/` 파일의 수정·삭제를 잡고, (c) `install_hook` 이 pre-commit 에 같은 검사를 건다(설치는 사람이 결정한다). 저장소의 `.claude/hooks/journal-guard.sh` 는 에이전트의 Edit/Write 를 막는 별도 장치다.
- §5: `_thesis_problems` → `validate_thesis` 가 `invalidations` 가 비면 거부한다. §3: `evidence` 가 비면 거부한다.
- L2 제거: `record_from_dict` 가 `l2_tailwind` 를 조용히 버리지 않고 거부한다.
- `suffix` 를 `_theme_tag` 로 씻어 `journal/` 밖으로 나가는 경로(`../x`)를 막는다.

## 심층 리뷰

1. **위험 · VERIFIED** — 쓰다 죽으면 스스로 복구되지 않는 상태가 남는다. `write_record` 는 `snap_path.write_text(...)` 다음에 `md_path.write_text(text, ...)` 를 한다. 둘 사이에서 실패하면 고아 스냅샷이 남고, 재시도하면 `if snap_path.exists(): raise JournalImmutable(f"{snap_path.name} 이 이미 있다 (append-only).")` 로 거부된다. 사람이 커밋 안 된 고아 파일을 직접 지워야 하는데, 에러 문구는 "append-only" 라서 지우면 안 되는 것처럼 읽힌다. `ingest` 에서는 이 경우가 `reject_blocked` 로 보고된다.
2. **위험 · SUSPECTED** — 존재 확인(`md_path.exists()`)과 쓰기(`write_text`) 사이가 원자적이지 않다. 두 프로세스(예: cron 월간 + 손으로 돌린 `ops ingest-theses`)가 같은 날 같은 테마를 쓰면 늦게 쓴 쪽이 덮는다. `open(md_path, "x")` 한 줄로 막을 수 있다.
3. **위험 · VERIFIED** — append-only 는 작업트리 대 HEAD 만 본다. `verify_append_only` 는 `git diff HEAD -- journal` 이라서 **이미 커밋된** 수정(amend·rebase·저널을 고친 새 커밋)은 잡지 못한다. pre-commit 훅은 설치돼 있지 않고(CLAUDE.md 가 그렇게 적는다), CI 에서도 `msa journal verify` 를 돌리지 않는다(`.github/` 에 해당 호출이 없다). 결국 강제 수단은 에이전트용 PreToolUse 훅뿐이다.
4. **개선 · SUSPECTED** — `list_snapshots` 의 glob `f"*-{_theme_tag(theme)}-*{THESIS_SUFFIX}"` 는 테마 토큰이 다른 테마 이름의 부분이면 섞일 수 있다. `_theme_tag` 가 `-` 를 남기므로 `gold` 와 `gold-miners` 같은 하이픈 테마가 있으면 `*-gold-*` 가 두 테마의 스냅샷을 함께 잡고, diff 상대가 엉뚱해진다. 오늘 테마 id 는 밑줄을 쓰는 것으로 보이나 규약으로 강제되지는 않는다.
5. **위험 · VERIFIED** — `load_entries` 는 front matter 가 없는 `.md` 를 `except ValueError: continue` 로 세지 않고 건너뛴다. 이를 읽는 캘리브레이션·기각 대장·점검이 빠진 항목을 모른다(§2). 반대로 front matter 의 YAML 문법 오류는 `yaml.YAMLError`(`ValueError` 의 하위가 아니다)라서 잡히지 않고 호출자 전체를 죽인다. 같은 "손상된 항목" 인데 결과가 정반대다.
6. **개선 · VERIFIED** — `record_from_dict` 는 타입 변환을 하지 않는다. `scoreboard_rank: "3"` 같은 문자열은 dataclass 생성을 통과하고, `validate()` 의 `self.scoreboard_rank <= 0` 에서 `TypeError` 가 난다. 이 호출은 `try` 밖이라 `IncompleteEntry` 로 바뀌지 않는다.
7. **좋은 점 · VERIFIED** — 누락 필드를 한 번에 전부 나열한다(`_reject`). `_snapshot_path` 가 `with_suffix` 대신 문자열로 `.md` 를 잘라 `-v1.2.md` 가 다른 항목과 부딪치지 않게 한다. `install_hook` 은 `newline="\n"` 으로 CRLF 셔뱅 문제를 피하고, worktree 에서는 `--git-common-dir` 로 공용 훅 디렉터리를 찾는다.
8. **좋은 점 · VERIFIED** — `_git` 은 `check` 일 때 0 이 아닌 종료를 `RuntimeError` 로 올린다. 빈 출력을 "위반 없음" 으로 읽는 일이 없다.

## 테스트

- `tests/test_ops_journal.py` — 6종 필수 필드 거부, 스냅샷·덮어쓰기 거부, 점검 diff, front matter 날짜순, 템플릿, `verify` 의 수정·삭제·새 파일, pre-commit 차단, 스펙 기반 필수 필드, suffix 정리·탈출 방지, `date` 누락, 축 값 타입.
- 간접: `tests/test_ops_ingest.py`(`test_journal_verify_stays_green_after_ingest`), `tests/test_ops_calibration.py`, `tests/test_foundation.py`.
- 빈 곳: (1) 스냅샷만 쓰고 md 를 못 쓴 뒤의 재시도. (2) front matter YAML 문법 오류 시 `load_entries` 의 동작. (3) 하이픈 테마의 스냅샷 glob 충돌. (4) 커밋된 수정(HEAD 이후)은 검사 범위 밖이라는 사실을 고정하는 테스트.
