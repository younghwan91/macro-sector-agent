# src/msa/l2/regime.py

**이 파일은 제거된 L2(거시 인과 DAG)가 아니다.** L2 는 2026-08-23 에 제거됐고(`docs/13` §9 → C안,
`journal/2026-08-23-l2-removed.md`), `src/msa/l2/` 디렉터리는 지금 **P2 매크로 레짐**(`docs/25` 사전 등록, 패키지 머리말의
이름은 "L2′")을 담는다. 차이는 `docs/25` §3 표 하나로 요약된다: 테마 **점수**를 조정하지 않고, `cycle_class` 8칸에 3값
판정(tailwind·neutral·headwind)을 붙여 트리아지 **R 축 계수**로만 쓴다(1.00·0.85·0.70). 자유도는 8 × 3 이다.

이 모듈은 그 판정 문서의 계약(검증)·저장·읽기와 테마별 계수 변환을 맡는다. 판정을 만드는 LLM 호출은 `l2/analyst.py` 다.
소비자는 `msa.triage`(R 축), `msa.sector`(관문 ⑤ `macro`), `pipeline/daily.py`(`_regime_block`), CLI `msa regime` 이다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `VERDICTS` | `("tailwind", "neutral", "headwind")` | — | — | `l2/analyst.py` |
| `REGIME_TILT` | `{tailwind: 1.00, neutral: 0.85, headwind: 0.70}` | — | — | `triage.py`, `sector.py`, `basis.py`(레지스트리), `tests/test_sector_gates.py` |
| `CYCLE_CLASSES` | `msa.themes.CYCLE_CLASSES` **같은 객체** | — | — | `l2/analyst.py`, `sector.py`, 테스트 |
| `RegimeRejected` | `Rejected, ValueError` 하위 | — | — | 내부 |
| `tilt_for(verdict)` | 판정 → 계수, 없으면 1.0 | `float` | `ValueError`(모르는 판정) | 내부, `sector.py` |
| `validate(doc)` | 계약 검사 | `None` | `RegimeRejected` | `cli.py`(`regime`), 내부(`write`) |
| `path_for(root, week)` | `<root>/<week>.yaml` | `Path` | — | 내부 |
| `write(root, doc)` | 검증 후 저장(덮어쓰기 허용) | `Path` | `RegimeRejected`, IO | `cli.py` |
| `read(root, week)` | 그 주 문서, 없으면 None | `dict \| None` | YAML 오류 | 테스트 |
| `pick(root, asof=None)` | 기준일의 주 이하에서 가장 최근 주 + 나이·낡음·건너뛴 파일 (#38) | `Pick` | YAML 오류 | `pipeline/daily.py` |
| `latest(root, asof=None)` | `pick(...).doc` | `dict \| None` | YAML 오류 | `cli.py`(`--show`) |
| `tilts_by_theme(doc, theme_classes)` | 테마 → 계수, 합성 문서는 무시 | `dict[str, float]` | `ValueError`(모르는 판정) | `pipeline/daily.py`, 테스트 |
| `declared_constants()` | 리포트용 선언 묶음 | `dict` | — | `pipeline/daily.py`, 테스트 |

## 데이터 흐름

- 입력: `state/regime/<YYYY-Www>.yaml`(`paths().regime`, `MSA_STATE`; `.gitignore` 대상). `analyst.run` 이 만든 dict.
  DuckDB·네트워크 접근 없음.
- 변환: `validate` — `week` 비어 있지 않음, `classes` 가 비어 있지 않은 매핑, 칸마다 (8칸 중 하나, 매핑, 판정 3값, `mechanism`
  비어 있지 않음, `invalidations` ≥ 1, `evidence` ≥ 1, 각 증거의 `source_url` 이 `^https?://\S+$`, `claim` 비어 있지 않음).
  `tilts_by_theme` — 문서에 `synthetic` 이 있으면 문서를 없는 것으로 보고, 테마 → `cycle_class` → 판정 → 계수.
- 출력: YAML 파일, 또는 테마별 계수 dict.
- PIT: 백테스트 경로가 없다(`docs/25` §4.1 "레짐 판정이 맞았는지 잴 수 없다" — 선택한 성질). 오늘의 판정만 다루며 `asof` 는
  analyst 가 문서에 적는다. 일간 실행은 `pick(root, asof)` 로 기준일의 주 이하 파일만 고르고 그 나이를 다이제스트에 적는다
  (#38, `REGIME_STALE_WEEKS` 를 넘으면 경고). 리뷰 당시 `latest()` 는 asof 를 보지 않고 파일명 사전순 마지막을 골랐다.

## 불변식·규칙

- **§1**: `REGIME_TILT` 는 `NoBasis` 로 `msa.basis` 에 등록된 선언값이다(`docs/25` §3.4 "근거가 없다"). 값을 바꾸면 레지스트리
  테스트가 근거 수정을 요구한다. 결과를 보고 옮기지 않는다. 8칸·3값을 늘리지 않는다(`_check_class` 가 모르는 칸을 거부).
- **§3**: 증거가 없거나 URL 이 아니면 저장 거부.
- **§5**: `invalidations` 가 비면 저장 거부.
- **§2**: 모르는 판정은 중립으로 떨어뜨리지 않고 `ValueError`(`tilt_for`). 문서가 없으면 1.0 이지만 `analyst.summarize` 가
  "판정을 안 돌렸다는 뜻이지 중립이 아니다" 라고 따로 적는다.
- `docs/25` §3.3(R 축에만)은 이 모듈이 아니라 `msa.triage` 가 집행한다.

## 심층 리뷰

1. **위험 · VERIFIED** — `validate` 는 들어온 칸만 검사한다(`for name, body in classes.items(): _check_class(...)`). **8칸이 전부
   있는지는 보지 않는다.** `analyst.SCHEMA` 는 8칸을 `required` 로 두지만 기본 제공자 `claude_code` 는 최상위 `required` 만 확인한다
   (`l3/claude_code.py::_missing_required` "최상위 `required` 만 본다"). 빠진 칸의 테마는 `tilts_by_theme` 에서 1.0 을 받는데, 같은
   문서의 `neutral` 칸은 0.85 다. 즉 **판정을 빠뜨린 칸이 명시적 중립보다 앞으로 밀린다**(순풍과 같은 대우). 프롬프트는 "칸을
   빠뜨리면 거부된다" 고 약속한다(`analyst.build_request`). `validate` 가 `set(classes) == set(CYCLE_CLASSES)` 를 요구하면 약속과
   코드가 맞는다.
2. **위험 · VERIFIED** — `write` 는 같은 주 파일을 덮어쓴다(docstring: "덮어쓰기는 허용한다 — 같은 주를 다시 돌리는 것은 정정").
   그런데 CLI `msa regime --dry-run` 은 MockProvider 의 **합성 문서**(`synthetic: True`)를 `--no-write` 없이 같은 경로에 저장한다
   (`cli.py`: `kind = "mock" if dry_run else provider` → `_regime.write(root, doc)`). 같은 주에 실제 판정이 있었다면 지워진다.
   다른 주라도 `latest()` 가 그 합성 문서를 고르고 `tilts_by_theme` 가 무시하므로 **직전의 실제 레짐까지 가려진다** — 계수 전부
   1.0. `state/regime/` 은 gitignore 라 되돌릴 이력도 없다. `write` 가 `synthetic` 문서를 실제 문서 위에 쓰지 않게 하거나, `latest()`
   가 합성 문서를 건너뛰게 하면 막힌다.
3. **위험 · VERIFIED** — `latest()` 는 `sorted(root.glob("*.yaml"))[-1]` 이다. docstring 은 "ISO 주(`YYYY-Www`)라 사전순 = 시간순"
   이라고 하지만 `validate` 는 `week` 형식을 검사하지 않는다. CLI 기본값은 `f"{iso.year}-W{iso.week:02d}"`(0 채움)이지만 `--week 2026-W9`
   처럼 0 을 안 채운 값이 한 번 들어오면 `2026-W9` 가 `2026-W35` 뒤로 정렬돼 몇 달 동안 "최신" 으로 읽힌다. `week` 를
   `^\d{4}-W\d{2}$` 로 검사하면 막힌다. 같은 이유로 `path_for(root, week)` 는 `week` 에 경로 구분자가 들어와도 막지 않는다.
4. **개선 · VERIFIED** — 증거 검사가 `source_url`·`claim` 만 본다. `CLAUDE.md` §3 의 계약은 `{claim, source_url, date, reliability}`
   이고 `analyst.SCHEMA` 도 `date` 를 `required` 로 둔다. `l35/balance.validate` 는 `reliability` 를 L3 어휘(`RELIABILITY`)로 검사한다.
   같은 계약을 승계한다고 머리말이 선언했으므로(`docs/25` §3.2 "기존 L3 계약을 그대로 승계") `date`·`reliability` 도 같은 강도로
   보는 편이 맞다.
5. **좋은 점 · VERIFIED** — `CYCLE_CLASSES = _THEME_CYCLE_CLASSES` 로 **같은 객체**를 재노출하고 테스트(`test_cycle_classes_are_the_same_object_as_themes`)
   가 `is` 로 검사한다. `tilt_for` 가 모르는 판정을 중립으로 떨어뜨리지 않고 거부한다 — 오타 하나가 계수를 바꾸지 못한다.
6. **좋은 점 · VERIFIED** — `tilts_by_theme` 가 `synthetic` 문서를 계수 0개로 취급해 `--dry-run` 이 실제 읽는 순서를 바꾸지 못하게
   한다(`tests/test_hedge_fund_invariants.py::test_synthetic_regime_produces_no_tilt`). 다만 심층 2 처럼 "실제 문서를 가린다" 는
   반대 방향의 효과는 남는다.

## 테스트

- `tests/test_l2_regime.py`: 계수 3값, 문서 없음 → 1.0, 모르는 판정 거부, 증거·무효화 필수, 모르는 칸 거부, URL 형식, 왕복,
  없는 주 None, 테마 매핑, R 만 낮추고 J·C·구획은 못 건드림(트리아지 쪽), 선언 묶음, 같은 객체, `themes.yaml` 의 칸 유효성,
  daily 블록 2종.
- `tests/test_hedge_fund_invariants.py`: R 축 한정, 합성 레짐 무계수. `tests/test_sector_gates.py`: 관문 ⑤ 와 `REGIME_TILT`.
- 공백: 8칸 일부만 있는 문서의 저장, `--dry-run` 이 실제 문서를 덮어쓰거나 가리는 경우, 0 을 안 채운 `week` 의 `latest()` 정렬,
  증거 `date`·`reliability` 누락 — 테스트가 없다.
