# src/msa/ops/readme_block.py

`digest.json`(일간 다이제스트)을 README 의 `<!-- MSA:LATEST -->` … `<!-- /MSA:LATEST -->` 블록 텍스트로 렌더하고, 마커 사이만 갈아 끼운다. 결론 한 줄(`_headline`), 판별표, 눌린 종목 표(`_dip_lines`), 증거 실사·집중·관문 한 줄을 만든다.
파이프라인에서는 `msa run daily` 의 마지막 `readme` 단계다. `_headline`·`_dip_lines`·`_triage_order` 는 `pipeline/daily.render_digest_md` 도 그대로 쓰므로, 두 문서가 같은 결론을 말하는 단일 출처 역할도 한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `BEGIN`, `END` | 마커 문자열 | — | — | 내부, tests |
| `TOP_N` | `8` — 블록 판별표 행 수 | — | — | 내부 |
| `PULLBACK_MARK` | `-0.15` (선언값, 근거 없음) | — | — | `msa/triage.py`, `msa/basis.py`(근거 장부) |
| `MarkerMissing` | `RuntimeError` | — | — | `pipeline/daily.py` |
| `render_block(digest, *, today=None)` | 블록 텍스트(마커 포함) | `str` | `AssertionError`(결론 줄 굵게 중첩) | `pipeline/daily.py`(`_update_readme`), tests |
| `update_readme(readme, block)` | 마커 사이 교체 | `bool`(바뀌었나) | `MarkerMissing`, `OSError` | `pipeline/daily.py` |
| `_headline`, `_dip_lines`, `_triage_order` | 밑줄 이름이지만 다른 모듈이 import 한다 | — | — | `pipeline/daily.py`(`_conclusion_lines`) |

## 데이터 흐름

입력
- `digest` dict: `scan.asof/store_end`, `themes[*]`(picks, thesis, flags), `judged`, `triage.rows`, `evidence_audit`, `risk.partitions`, `sector`.
- `state/evidence_resolutions/<theme>.yaml` → `_resolved_ids` 가 `ops.resolutions.effective` 로 직접 읽는다.
- 시계: `date.today()`(블록 제목), `msa.dates.last_possible_us_session()`(현재 UTC → America/New_York, 16시 마감 전이면 전일, 주말이면 금요일까지 물러남).
- README 파일 텍스트.

변환
1. `_headline`: 편입 가능 판정은 `judged` 전체에서 세고(상위 K 밖 포함), 눌린 종목은 상위 K 의 편입 가능 테마 명단 중 `from_52w_high <= PULLBACK_MARK` 인 것이다. 경우는 다섯 가지다: 판정 없음 / 전부 K 밖 / 명단 0 / 눌린 것 없음 / 차트 대상 N.
2. 스토어 지연은 `store_end < last_possible_us_session()` 이면 경고 인용구를 붙인다.
3. 표: 판별(`portfolio_eligible`), 명단 크기(`—` 와 `0` 을 구별), 플래그.
4. `_dip_lines`: triage 가 있으면 그 순서, 없으면 테마·티커 순. `charts.block` 막대와 표를 붙인다.
5. `update_readme`: 첫 `BEGIN` 과 첫 `END` 사이를 교체하고, 같으면 쓰지 않는다.

출력: README 파일 한 개(`write_text`, 원자적이지 않음). 커밋하지 않는다. 같은 날 같은 digest 면 `False`(멱등)이고, 날짜가 바뀌면 제목(`오늘의 결론 · {now}`)이 바뀌어 다시 쓴다.

## 불변식·규칙

- §7: 블록에 수익률·승률이 없다. 가격·ADV·52주 고점 대비만 있고, 꼬리 `<sub>` 가 "성과 수치는 없다" 를 적는다 (`test_block_carries_no_performance_numbers`).
- §2: 마커가 없으면 붙이지 않고 `MarkerMissing` 을 던진다. triage 계산 불가(`None`)는 0 으로 넣지 않는다. 명단을 모르는 경우(`—`)와 0 을 구별한다. 8개 넘는 눌린 종목은 "외 N종목" 으로 센다.
- §1: `PULLBACK_MARK` 를 "근거 없음 — 선언값" 으로 적고 결론 문장에도 "(선언값)" 을 박는다.
- §8: "판정은 사람이 차트로 한다" 가 결론 문장에 들어간다.

## 심층 리뷰

1. **버그 의심(운영) · VERIFIED** — 기본 대상 README 에 마커가 없다. `pipeline/daily._update_readme` 의 기본 경로는 `REPO_ROOT / "README.md"` 인데, 오늘 `README.md` 에 `MSA:LATEST` 문자열이 0회 나온다(`grep -c MSA README.md` → 0). 커밋 `decaa58`(2026-11-24, README 재구성)이 블록을 `docs/guide.md`·`docs/guide.en.md` 로 옮겼다. 그래서 매일 `update_readme` 가 `MarkerMissing` 을 던지고, 일간 단계 표에는 `readme: skipped` 로만 남는다. CLAUDE.md 운영 절("`msa run daily` 는 `README.md` 의 … 블록을 다시 쓴다", 커밋 메시지 규약)은 더 이상 사실이 아니다. 블록의 사본은 `docs/guide.md` 에 2026-11-24 상태로 얼어 있다. 결정이 필요하다: 블록을 README 로 되돌릴지, 대상 경로를 바꿀지, 기능을 접고 문서를 고칠지.
2. **위험 · SUSPECTED** — `update_readme` 는 `text.find(BEGIN)`·`text.find(END)` 로 **첫** 출현을 쓴다. 마커 문자열을 설명하는 문장(예: CLAUDE.md 처럼 백틱 안의 `<!-- MSA:LATEST -->`)이 대상 파일의 블록보다 앞에 있으면 그 지점부터 덮어쓴다. 오늘 대상 파일에는 그런 문장이 없지만 `docs/guide.md` 로 대상을 옮기면 확인해야 한다.
3. **위험 · VERIFIED** — `_resolved_ids` 는 `except Exception: return {}` 로 대장 읽기 실패를 삼킨다. 결과는 "아무것도 빼지 않는다" 라서 안전한 쪽이지만, 대장이 깨졌다는 사실은 어디에도 남지 않는다. 같은 대장을 `daily.build_triage_block` 은 예외를 삼키지 않고 읽으므로, 대장이 깨지면 triage 단계에서 실행 전체가 죽고 여기서는 조용하다. 두 경로의 처리가 다르다.
4. **개선 · VERIFIED** — `_sector_line` 의 `return " " + head.replace("**", "**")` 는 아무것도 바꾸지 않는 치환이다. 의도가 굵게 표시를 지우는 것이었다면 버그이고, 아니라면 삭제할 코드다.
5. **개선 · VERIFIED** — `render_block` 이 런타임 불변식을 `assert "**" not in verdict` 로 검사한다. `python -O` 에서는 사라진다. `_headline` 이 테마 이름을 백틱으로만 감싸므로 오늘 위반 경로는 없다.
6. **개선 · VERIFIED** — `_dip_lines` 의 `f"{d.get('from_52w_high', float('nan')):+.0%}"` 는 값이 없으면 `+nan%` 를 찍는다. `_pullbacks` 가 숫자만 통과시키므로 도달하지 않는 경로다.
7. **좋은 점 · VERIFIED** — 스토어 신선도를 KST 달력이 아니라 미 동부 마지막 가능 세션으로 잰다. "2일 낡음" 오탐을 구조적으로 없앴다. 편입 가능 모집단을 상위 K 가 아니라 `judged` 전체로 잡아 "통과 0개" 거짓 결론을 막는다.
8. **좋은 점 · VERIFIED** — `update_readme` 는 내용이 같으면 쓰지 않으므로 같은 날 재실행이 git diff 를 만들지 않는다.

## 테스트

- `tests/test_readme_block.py` — 기각 테마 제외, 눌린 종목, 전부 고점권, 미판별 테마, 빈 명단, 편입 여부 표시, 성과 수치 없음, 스토어 지연, 마커 사이만 교체, 마커 없음 거부, K 밖 편입 가능, 정렬, 레드플래그, 굵게 중첩.
- `tests/test_ops_readme_block.py` — 미 거래일 기준 신선도, 진짜 지연 경고, triage 정렬, 집중 경고, 처리한 증거 제외.
- `tests/test_pipeline_daily.py::test_tests_never_touch_the_repository_readme`.
- 빈 곳: 저장소의 실제 `README.md` 에 마커가 있는지 확인하는 테스트가 없다. 있었다면 `decaa58` 에서 위 1번이 잡혔을 것이다.
