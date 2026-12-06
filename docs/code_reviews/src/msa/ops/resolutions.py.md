# src/msa/ops/resolutions.py

증거 처리 대장(`state/evidence_resolutions/<theme>.yaml`)의 읽기·덧붙이기 모듈이다. 사람이 L3 증거 원문을 열어 `confirmed` / `refuted` / `unresolvable` 로 판정한 기록을 남기고, 같은 `evidence_id` 는 마지막 기록이 유효하다(`supersedes`).
파이프라인에서는 일간 트리아지의 J 축 입력(`daily.build_triage_block` → `triage.theme_trust`), 관문 ③(`sector.py`), README 결론의 "먼저 열 것" 제외(`readme_block._resolved_ids`)가 이 대장을 읽는다. 사람의 기록이라 저널처럼 git 에 커밋한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `VERDICTS` | `("confirmed", "refuted", "unresolvable")` | — | — | 내부 |
| `Resolution` | frozen `(evidence_id, resolved_by, date, verdict, note="", supersedes=False)` | — | — | tests, `triage.py` 타입 |
| `path_for(root, theme)` | `<root>/<theme>.yaml` | `Path` | — | 내부 |
| `load(root, theme)` | 전문(이력 포함) | `list[Resolution]` | `TypeError`(알 수 없는 키), `yaml.YAMLError` | `effective`, `append`, tests |
| `effective(root, theme)` | `evidence_id` 별 마지막 기록 | `list[Resolution]` | 위와 같음 | `pipeline/daily.py`, `ops/readme_block.py`, `sector.py` |
| `append(root, theme, entry)` | 검증 후 파일 전체 다시 쓰기 | `Path` | `ValueError` | **tests 뿐** (`tests/test_ops_resolutions.py`, `test_sector_gates.py`, `test_ops_readme_block.py`) |
| `summary(entries)` | 판정별 건수(세 칸 항상) | `dict[str,int]` | — | `pipeline/daily.py`, tests |

## 데이터 흐름

- 입력: `state/evidence_resolutions/<theme>.yaml` — 오늘 `cement_aggregates`·`managed_care`·`shipping_container` 세 파일이 커밋돼 있다. env·DB·네트워크는 쓰지 않는다.
- 변환: `load` 는 `yaml.safe_load` 한 목록의 각 dict 를 `Resolution(**r)` 로 만든다. `effective` 는 파일 순서대로 `evidence_id` 별 마지막 기록을 남기고 id 순으로 정렬한다. `append` 는 (1) verdict enum 검사, (2) 같은 id 가 있는데 `supersedes` 가 아니면 거부, (3) `supersedes` 인데 앞 기록이 없으면 거부, (4) 기존 목록 + 새 항목으로 파일 전체를 `write_text` 한다.
- 출력: 대장 YAML. `append` 는 원자적이지 않다(read → 전체 재작성). 같은 항목을 두 번 `append` 하면 두 번째가 거부되므로 멱등 쪽으로 실패한다.

## 불변식·규칙

- §6 정신(append-only)을 이 대장에 적용한다: 같은 id 재기록은 `supersedes=True` 로 덧붙일 때만 허용하고, 앞 기록은 남는다.
- §1: 판정 셋에 비율·임계를 두지 않는다. 점수 영향(`refuted` → J 상한 0.25)은 `triage` 쪽 상수다.
- §2: `summary` 는 0건 칸도 항상 낸다("안 읽었다" 와 "0건" 을 구별한다).

## 심층 리뷰

1. **위험 · VERIFIED** — append-only 를 강제하는 코드가 운영 경로에 없다. `append` 를 부르는 곳은 테스트뿐이고 CLI 명령도 없다(`grep` 결과: `cli.py` 에 `evidence_resolutions` 참조 없음). 운영에서 대장은 사람이 YAML 을 손으로 고쳐서 만든다. 커밋된 줄을 수정하거나 삭제해도 막는 장치가 없다. `.claude/hooks/journal-guard.sh` 는 `*/journal/*` 경로만 보고, `msa journal verify` 도 `journal/` 만 본다. docstring 의 "대장을 고칠 수 있으면 대장이 검증하는 대상이 대장 자신이 되어 버린다" 는 경고가 현실에서는 지켜지지 않는 상태다.
2. **위험 · VERIFIED** — `load` 는 값을 검증하지 않는다. 손으로 쓴 항목의 `verdict` 오타(`refuted ` 처럼 공백이 붙은 경우)나 문자열 `evidence_id: "17"` 은 그대로 통과한다. 오타 판정은 `summary` 의 세 칸 어디에도 세지지 않고 사라지며, 문자열 id 는 `readme_block._audit_line` 의 `i not in done.get(th, set())`(정수 비교)에서 매치되지 않아 "이미 처리한 증거" 가 다시 "먼저 열 것" 으로 나온다. `append` 에만 있는 enum 검사를 `load` 에도 두어야 운영 경로(손 편집)가 보호된다.
3. **위험 · SUSPECTED** — 알 수 없는 키(예: 사람이 덧붙인 `url:`)가 있으면 `Resolution(**dict(r))` 이 `TypeError` 를 낸다. 이 예외는 `daily.build_triage_block` 에서 잡히지 않으므로 일간 실행의 triage 이후 단계 전체가 중단된다. `readme_block._resolved_ids` 는 같은 예외를 삼킨다. 한 파일의 한 줄이 두 경로에서 정반대로 처리된다.
4. **개선 · VERIFIED** — `effective` 는 "파일 순서의 마지막" 을 유효 판정으로 본다. `supersedes` 플래그는 `append` 의 허용 조건일 뿐 `effective` 의 판단에 쓰이지 않는다. 손 편집으로 `supersedes` 없이 같은 id 가 두 번 들어가도 뒤 것이 조용히 이긴다.
5. **좋은 점 · VERIFIED** — 판정 뒤집기를 "고치기" 가 아니라 "승계 기록 덧붙이기" 로 모델링했다. 이력이 남고 점수는 `effective` 만 읽어 이중 계상을 피한다. `summary` 가 `effective` 결과를 받아야 한다는 함정도 docstring 에 적혀 있다.

## 테스트

- `tests/test_ops_resolutions.py` — 왕복, 없는 테마, append-only, 앞 기록 유지, verdict enum, summary, theme_trust 연동(refuted 상한·confirmed·unresolvable), 경로, supersede 규칙, effective 의 이중 계상 방지.
- 간접: `tests/test_sector_gates.py`, `tests/test_ops_readme_block.py`, `tests/test_triage.py`.
- 빈 곳: (1) 손 편집한 파일(잘못된 verdict, 문자열 id, 모르는 키)을 `load`/`effective` 가 어떻게 처리하는지. (2) 커밋된 대장 줄의 수정·삭제를 잡는 검사(저널의 `verify_append_only` 에 해당하는 것)가 없다.
